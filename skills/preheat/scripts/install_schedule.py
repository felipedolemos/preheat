#!/usr/bin/env python3
"""Stage 3: Native + OS schedule installer, status inspector, and uninstaller for Preheat.

Supports:
  - claude-cloud      : Prints native Claude Code `/schedule` / `RemoteTrigger` setup payload (sleep-proof)
  - antigravity-cloud : Prints native Antigravity Web Cloud Automation / Remote Agent setup payload (sleep-proof)
  - codex-cloud       : Prints native Codex Cloud / ChatGPT Scheduled Task setup payload (sleep-proof)
  - antigravity       : Writes ~/.gemini/config/sidecars/preheat-quota/sidecar.json (local, always-on machine)
                        (NEVER modifies user_config.json; instructs user to enable in dashboard)
  - codex-app         : Writes ~/.codex/automations/preheat/automation.toml (local, always-on machine)
  - launchd           : macOS native LaunchAgent (~/Library/LaunchAgents/dev.preheat.<provider>.plist)
  - cron              : Managed crontab entry tagged with `# preheat:<provider>`
  - windows-task      : Prints Windows Task Scheduler (`schtasks` / PowerShell) setup command

Supports --dry-run, --status, and --uninstall for clean, reversible management.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import plistlib
import re
import shlex
import shutil
import stat
import subprocess
import sys
from pathlib import Path
from typing import Any

# Import pure helpers from sibling analyze_patterns.py
SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from analyze_patterns import build_rrule, format_cron_days, parse_cron_days, parse_hhmm  # noqa: E402
from detect_env import detect_iana_timezone, find_binary  # noqa: E402

DEFAULT_PROMPT = "Preheat check-in: reply with OK and take no other actions."
CLI_DEFAULT_PROMPT = "Reply with OK."
PROVIDERS = ("claude", "codex", "antigravity")
BACKENDS = (
    "claude-cloud",
    "antigravity-cloud",
    "codex-cloud",
    "antigravity",
    "codex-app",
    "launchd",
    "cron",
    "windows-task",
)


def preheat_root(home: Path) -> Path:
    return home / ".preheat"


def launchd_label(provider: str) -> str:
    return f"dev.preheat.{provider}"


def launchd_plist_path(home: Path, provider: str) -> Path:
    return home / "Library" / "LaunchAgents" / f"{launchd_label(provider)}.plist"


def antigravity_sidecar_path(home: Path) -> Path:
    return home / ".gemini" / "config" / "sidecars" / "preheat-quota" / "sidecar.json"


def codex_automation_path(home: Path) -> Path:
    codex_home = Path(os.environ.get("CODEX_HOME", str(home / ".codex"))).expanduser()
    return codex_home / "automations" / "preheat" / "automation.toml"


def runner_script_path(home: Path, provider: str) -> Path:
    return preheat_root(home) / f"run-{provider}.sh"


def generate_runner_script(
    provider: str,
    home: Path,
    prompt: str,
    model: str | None = None,
    bin_path: str | None = None,
) -> str:
    root = preheat_root(home)
    workdir = root / "workdir"
    logs_dir = root / "logs"
    log_file = logs_dir / f"{provider}.log"
    runs_jsonl = root / "runs.jsonl"

    binary_name = {"claude": "claude", "codex": "codex", "antigravity": "agy"}[provider]
    resolved_bin = bin_path or find_binary(binary_name) or binary_name
    safe_prompt = shlex.quote(prompt)
    safe_bin = shlex.quote(resolved_bin)

    if provider == "claude":
        effective_model = model or "haiku"
        invoke_cmd = (
            f'"$BIN" -p {safe_prompt} '
            f"--model {shlex.quote(effective_model)} "
            "--max-turns 1 --no-session-persistence"
        )
    elif provider == "codex":
        model_flag = f"-m {shlex.quote(model)} " if model else ""
        invoke_cmd = f'"$BIN" exec --skip-git-repo-check {model_flag}{safe_prompt}'
    else:
        model_flag = f"--model {shlex.quote(model)} " if model else ""
        invoke_cmd = f'"$BIN" -p {safe_prompt} {model_flag}'.strip()

    return f"""#!/usr/bin/env bash
# Managed by Preheat (https://github.com/felipedolemos/preheat)
set -euo pipefail

export PATH="/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin:$HOME/.claude/local:$HOME/.npm-global/bin:$PATH"

WORKDIR={shlex.quote(str(workdir))}
LOG_FILE={shlex.quote(str(log_file))}
RUNS_FILE={shlex.quote(str(runs_jsonl))}
BIN={safe_bin}

mkdir -p "$WORKDIR" {shlex.quote(str(logs_dir))}

if [ ! -x "$BIN" ]; then
  BIN="$(command -v {shlex.quote(binary_name)} || true)"
fi

TS="$(date -u +"%Y-%m-%dT%H:%M:%SZ")"
if [ -z "$BIN" ]; then
  echo "[$TS] ERROR: '{binary_name}' binary not found in PATH" >> "$LOG_FILE"
  exit 127
fi

START_SEC="$(date +%s)"
cd "$WORKDIR"

set +e
OUTPUT="$({invoke_cmd} 2>&1)"
EXIT_CODE=$?
set -e

END_SEC="$(date +%s)"
DURATION="$((END_SEC - START_SEC))"

printf '[%s] provider=%s exit=%d duration=%ss\\n' "$TS" "{provider}" "$EXIT_CODE" "$DURATION" >> "$LOG_FILE"
if [ "$EXIT_CODE" -ne 0 ]; then
  printf '[%s] stderr_tail: %s\\n' "$TS" "$(printf '%s' "$OUTPUT" | tail -n 3 | tr '\\n' ' ')" >> "$LOG_FILE"
fi
printf '{{"timestamp":"%s","provider":"%s","exit_code":%d,"duration_sec":%d}}\\n' \\
  "$TS" "{provider}" "$EXIT_CODE" "$DURATION" >> "$RUNS_FILE"

exit "$EXIT_CODE"
"""


def build_antigravity_sidecar(
    hour: int,
    minute: int,
    days: list[int],
    tz_name: str,
    prompt: str,
    model: str | None = None,
) -> dict[str, Any]:
    cron_days = format_cron_days(days)
    cron_tz = f"CRON_TZ={tz_name} {minute} {hour} * * {cron_days}"

    args = [cron_tz, "--reuse-conversation", "agentapi", "new-conversation"]
    if model:
        args.append(f"--model={model}")
    args.extend(["--", prompt])

    day_desc = "Every day" if cron_days == "*" else f"On cron days {cron_days}"
    return {
        "builtin": "schedule",
        "args": args,
        "restart_policy": "always",
        "display_name": "Preheat 5h Quota Window",
        "description": (
            f"{day_desc} at {hour:02d}:{minute:02d} ({tz_name}), sends a minimal check-in "
            "to preheat your 5-hour quota window so it resets mid-morning."
        ),
    }


def build_codex_automation_toml(
    home: Path,
    hour: int,
    minute: int,
    days: list[int],
    prompt: str,
) -> str:
    workdir = preheat_root(home) / "workdir"
    rrule = build_rrule(days, hour, minute)
    escaped_prompt = prompt.replace('"""', '\\"\\"\\"')
    escaped_cwd = str(workdir).replace("\\", "\\\\").replace('"', '\\"')
    return (
        "version = 1\n\n"
        "[automation]\n"
        'name = "Preheat 5h Quota Window"\n'
        f'cwd = "{escaped_cwd}"\n'
        f'schedule = "{rrule}"\n\n'
        "[prompt]\n"
        'content = """\n'
        f"{escaped_prompt}\n"
        '"""\n'
    )


def build_launchd_plist(
    provider: str,
    home: Path,
    hour: int,
    minute: int,
    days: list[int],
) -> dict[str, Any]:
    runner = str(runner_script_path(home, provider))
    logs_dir = preheat_root(home) / "logs"

    if sorted(set(days)) == [0, 1, 2, 3, 4, 5, 6]:
        calendar_interval: Any = {"Hour": hour, "Minute": minute}
    else:
        calendar_interval = [{"Weekday": d, "Hour": hour, "Minute": minute} for d in sorted(set(days))]

    return {
        "Label": launchd_label(provider),
        "ProgramArguments": ["/bin/bash", runner],
        "StartCalendarInterval": calendar_interval,
        "WorkingDirectory": str(preheat_root(home) / "workdir"),
        "StandardOutPath": str(logs_dir / f"{provider}-launchd.out.log"),
        "StandardErrorPath": str(logs_dir / f"{provider}-launchd.err.log"),
        "RunAtLoad": False,
    }


def build_claude_cloud_payload(
    hour: int,
    minute: int,
    days: list[int],
    tz_name: str,
    prompt: str,
) -> dict[str, Any]:
    cron_days = format_cron_days(days)
    cron_expr = f"{minute} {hour} * * {cron_days}"
    return {
        "backend": "claude-cloud",
        "execution_location": "cloud",
        "works_when_laptop_asleep": True,
        "name": "Preheat 5h Quota Window",
        "cron": cron_expr,
        "timezone": tz_name,
        "prompt": prompt,
        "recommended_model": "haiku",
        "repository_required": False,
        "slash_command": f'/schedule "{prompt}" --cron "{cron_expr}"',
        "dashboard_url": "https://claude.ai/code/scheduled",
        "note": (
            "Claude Code Cloud Scheduled Tasks run on Anthropic infrastructure even while your laptop is closed, "
            "share your Pro/Max/Team 5-hour quota pool, and do not require attaching a GitHub repo. "
            "Use the built-in RemoteTrigger tool inside Claude Code (if available), run the /schedule command above, "
            "or create it at https://claude.ai/code/scheduled."
        ),
    }


def build_antigravity_cloud_payload(
    hour: int,
    minute: int,
    days: list[int],
    tz_name: str,
    prompt: str,
) -> dict[str, Any]:
    cron_days = format_cron_days(days)
    cron_expr = f"{minute} {hour} * * {cron_days}"
    cron_tz = f"CRON_TZ={tz_name} {cron_expr}"
    return {
        "backend": "antigravity-cloud",
        "execution_location": "cloud",
        "works_when_laptop_asleep": True,
        "name": "Preheat 5h Quota Window",
        "cron": cron_expr,
        "cron_tz": cron_tz,
        "timezone": tz_name,
        "prompt": prompt,
        "dashboard_url": "https://antigravity.google",
        "note": (
            "Antigravity Cloud Automations run inside Google-managed Hosted Remote Agents (included on personal "
            "Google AI Pro and Google AI Ultra — the exact plans with 5-hour rolling resets), so they fire even "
            "when your laptop is closed. Create this schedule in Antigravity Web (https://antigravity.google) "
            "via the Automations tab or `/automation`."
        ),
    }


def build_codex_cloud_payload(
    hour: int,
    minute: int,
    days: list[int],
    tz_name: str,
    prompt: str,
) -> dict[str, Any]:
    cron_days = format_cron_days(days)
    cron_expr = f"{minute} {hour} * * {cron_days}"
    rrule = build_rrule(days, hour, minute)
    return {
        "backend": "codex-cloud",
        "execution_location": "cloud",
        "works_when_laptop_asleep": True,
        "name": "Preheat 5h Quota Window",
        "time": f"{hour:02d}:{minute:02d}",
        "cron": cron_expr,
        "rrule": rrule,
        "timezone": tz_name,
        "prompt": prompt,
        "dashboard_url": "https://chatgpt.com",
        "usage_verification_url": "https://chatgpt.com/codex/settings/usage",
        "note": (
            "Create a recurring Scheduled Task on OpenAI cloud (ChatGPT Web -> Scheduled / Codex Cloud) so it "
            "fires while your laptop is asleep. After the first run, verify once at "
            "https://chatgpt.com/codex/settings/usage that your Codex 5-hour countdown started; if your tier "
            "keeps general chat and Codex buckets separate, run `codex exec` on an always-on machine or VPS."
        ),
    }


def build_windows_task_instructions(
    provider: str,
    hour: int,
    minute: int,
    days: list[int],
    prompt: str,
    model: str | None = None,
) -> dict[str, Any]:
    day_map = {0: "SUN", 1: "MON", 2: "TUE", 3: "WED", 4: "THU", 5: "FRI", 6: "SAT"}
    task_name = f"Preheat-{provider.capitalize()}"
    time_str = f"{hour:02d}:{minute:02d}"

    if sorted(set(days)) == [0, 1, 2, 3, 4, 5, 6]:
        sched_flags = f"/SC DAILY /ST {time_str}"
    else:
        win_days = ",".join(day_map[d] for d in sorted(set(days)))
        sched_flags = f"/SC WEEKLY /D {win_days} /ST {time_str}"

    escaped_prompt = prompt.replace("\\", "\\\\").replace('"', '\\"')
    if provider == "claude":
        eff_model = model or "haiku"
        action = f'claude -p \\"{escaped_prompt}\\" --model {eff_model} --max-turns 1 --no-session-persistence'
    elif provider == "codex":
        action = f'codex exec --skip-git-repo-check \\"{escaped_prompt}\\"'
    else:
        action = f'agy -p \\"{escaped_prompt}\\"'

    cmd = f'schtasks /Create /TN "{task_name}" {sched_flags} /TR "cmd /c cd /d %USERPROFILE%\\.preheat\\workdir && {action}" /F'
    uninstall_cmd = f'schtasks /Delete /TN "{task_name}" /F'

    return {
        "backend": "windows-task",
        "task_name": task_name,
        "install_command": cmd,
        "uninstall_command": uninstall_cmd,
        "note": "Create %USERPROFILE%\\.preheat\\workdir first, then run install_command in PowerShell or cmd.",
    }


def read_crontab() -> str:
    try:
        proc = subprocess.run(["crontab", "-l"], capture_output=True, text=True, check=False)
        if proc.returncode == 0:
            return proc.stdout
    except OSError:
        pass
    return ""


def write_crontab(content: str) -> None:
    proc = subprocess.run(["crontab", "-"], input=content, text=True, capture_output=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"Failed to update crontab: {proc.stderr.strip()}")


def upsert_crontab_line(existing: str, tag: str, new_line: str) -> str:
    lines = [ln for ln in existing.splitlines() if tag not in ln]
    lines.append(f"{new_line} {tag}")
    return "\n".join(lines).rstrip("\n") + "\n"


def remove_crontab_tag(existing: str, tag: str) -> tuple[str, bool]:
    orig_lines = existing.splitlines()
    kept = [ln for ln in orig_lines if tag not in ln]
    removed = len(kept) != len(orig_lines)
    out = ("\n".join(kept).rstrip("\n") + "\n") if kept else ""
    return out, removed


def install_schedule(
    provider: str,
    backend: str,
    hour: int,
    minute: int,
    days: list[int],
    tz_name: str,
    prompt: str,
    model: str | None,
    home: Path,
    dry_run: bool,
    skip_system_calls: bool = False,
) -> dict[str, Any]:
    if backend == "claude-cloud":
        return build_claude_cloud_payload(hour, minute, days, tz_name, prompt)

    if backend == "antigravity-cloud":
        return build_antigravity_cloud_payload(hour, minute, days, tz_name, prompt)

    if backend == "codex-cloud":
        return build_codex_cloud_payload(hour, minute, days, tz_name, prompt)

    if backend == "windows-task":
        return build_windows_task_instructions(provider, hour, minute, days, prompt, model=model)

    if backend == "antigravity":
        sidecar = build_antigravity_sidecar(hour, minute, days, tz_name, prompt, model=model)
        target = antigravity_sidecar_path(home)
        result: dict[str, Any] = {
            "backend": "antigravity",
            "provider": "antigravity",
            "dry_run": dry_run,
            "path": str(target),
            "display_name": sidecar["display_name"],
            "sidecar_id": "preheat-quota",
            "content": sidecar,
            "next_step": (
                "Enable 'Preheat 5h Quota Window' in the Antigravity Automations dashboard "
                "([Open Automations Dashboard](sidecar://dashboard)). "
                "This installer intentionally never edits user_config.json."
            ),
        }
        if not dry_run:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps(sidecar, indent=2) + "\n", encoding="utf-8")
        return result

    if backend == "codex-app":
        toml_text = build_codex_automation_toml(home, hour, minute, days, prompt)
        target = codex_automation_path(home)
        workdir = preheat_root(home) / "workdir"
        result = {
            "backend": "codex-app",
            "provider": "codex",
            "dry_run": dry_run,
            "path": str(target),
            "workdir": str(workdir),
            "content": toml_text,
            "next_step": (
                "Open Codex App -> Automations (or restart the Codex App) so it syncs "
                "'Preheat 5h Quota Window' from ~/.codex/automations/preheat/automation.toml."
            ),
        }
        if not dry_run:
            workdir.mkdir(parents=True, exist_ok=True)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(toml_text, encoding="utf-8")
        return result

    # Local runner backends: launchd or cron
    runner_path = runner_script_path(home, provider)
    workdir = preheat_root(home) / "workdir"
    logs_dir = preheat_root(home) / "logs"
    runner_text = generate_runner_script(provider, home, prompt=prompt, model=model)

    if backend == "launchd":
        plist_data = build_launchd_plist(provider, home, hour, minute, days)
        plist_path = launchd_plist_path(home, provider)
        uid = os.getuid() if hasattr(os, "getuid") else 501
        label = launchd_label(provider)
        load_cmd = ["launchctl", "bootstrap", f"gui/{uid}", str(plist_path)]
        bootout_cmd = ["launchctl", "bootout", f"gui/{uid}/{label}"]

        result = {
            "backend": "launchd",
            "provider": provider,
            "dry_run": dry_run,
            "runner_path": str(runner_path),
            "plist_path": str(plist_path),
            "label": label,
            "workdir": str(workdir),
            "log_path": str(logs_dir / f"{provider}.log"),
            "launchctl_loaded": False,
        }
        if not dry_run:
            workdir.mkdir(parents=True, exist_ok=True)
            logs_dir.mkdir(parents=True, exist_ok=True)
            runner_path.parent.mkdir(parents=True, exist_ok=True)
            runner_path.write_text(runner_text, encoding="utf-8")
            runner_path.chmod(runner_path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

            plist_path.parent.mkdir(parents=True, exist_ok=True)
            with plist_path.open("wb") as fh:
                plistlib.dump(plist_data, fh)

            if not skip_system_calls and platform.system().lower() == "darwin":
                subprocess.run(bootout_cmd, capture_output=True, text=True, check=False)
                proc = subprocess.run(load_cmd, capture_output=True, text=True, check=False)
                result["launchctl_loaded"] = proc.returncode == 0
                if proc.returncode != 0:
                    result["launchctl_warning"] = (
                        f"launchctl bootstrap exited {proc.returncode}: {proc.stderr.strip()}. "
                        f"You can load manually with: {' '.join(load_cmd)}"
                    )
        return result

    if backend == "cron":
        cron_days = format_cron_days(days)
        tag = f"# preheat:{provider}"
        cron_line = f"{minute} {hour} * * {cron_days} /bin/bash {shlex.quote(str(runner_path))}"
        result = {
            "backend": "cron",
            "provider": provider,
            "dry_run": dry_run,
            "runner_path": str(runner_path),
            "workdir": str(workdir),
            "log_path": str(logs_dir / f"{provider}.log"),
            "cron_entry": f"{cron_line} {tag}",
            "crontab_updated": False,
        }
        if not dry_run:
            workdir.mkdir(parents=True, exist_ok=True)
            logs_dir.mkdir(parents=True, exist_ok=True)
            runner_path.parent.mkdir(parents=True, exist_ok=True)
            runner_path.write_text(runner_text, encoding="utf-8")
            runner_path.chmod(runner_path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
            if not skip_system_calls:
                existing = read_crontab()
                updated = upsert_crontab_line(existing, tag, cron_line)
                write_crontab(updated)
                result["crontab_updated"] = True
        return result

    raise ValueError(f"Unsupported backend: {backend}")


def inspect_status(home: Path, skip_system_calls: bool = False) -> dict[str, Any]:
    entries: list[dict[str, Any]] = []

    # 1. Antigravity sidecar
    ag_path = antigravity_sidecar_path(home)
    if ag_path.is_file():
        schedule_str = None
        try:
            data = json.loads(ag_path.read_text(encoding="utf-8"))
            if isinstance(data.get("args"), list) and data["args"]:
                schedule_str = data["args"][0]
        except (OSError, json.JSONDecodeError):
            pass
        entries.append({
            "provider": "antigravity",
            "backend": "antigravity",
            "path": str(ag_path),
            "schedule": schedule_str,
        })

    # 2. Codex App automation
    cx_path = codex_automation_path(home)
    if cx_path.is_file():
        schedule_str = None
        try:
            text = cx_path.read_text(encoding="utf-8")
            m = re.search(r'^\s*schedule\s*=\s*"([^"]+)"', text, re.MULTILINE)
            if m:
                schedule_str = m.group(1)
        except OSError:
            pass
        entries.append({
            "provider": "codex",
            "backend": "codex-app",
            "path": str(cx_path),
            "schedule": schedule_str,
        })

    # 3. macOS launchd plists
    for provider in PROVIDERS:
        plist = launchd_plist_path(home, provider)
        if plist.is_file():
            sched: Any = None
            try:
                with plist.open("rb") as fh:
                    parsed = plistlib.load(fh)
                sched = parsed.get("StartCalendarInterval")
            except Exception:
                pass
            entries.append({
                "provider": provider,
                "backend": "launchd",
                "label": launchd_label(provider),
                "path": str(plist),
                "schedule": sched,
            })

    # 4. Crontab entries
    if not skip_system_calls:
        crontab_text = read_crontab()
        for line in crontab_text.splitlines():
            m = re.search(r"#\s*preheat:(claude|codex|antigravity)\b", line)
            if m:
                entries.append({
                    "provider": m.group(1),
                    "backend": "cron",
                    "entry": line.strip(),
                })

    # 5. Recent runs from ~/.preheat/runs.jsonl
    recent_runs: list[dict[str, Any]] = []
    runs_file = preheat_root(home) / "runs.jsonl"
    if runs_file.is_file():
        try:
            lines = [ln.strip() for ln in runs_file.read_text(encoding="utf-8").splitlines() if ln.strip()]
            for ln in lines[-5:]:
                try:
                    recent_runs.append(json.loads(ln))
                except json.JSONDecodeError:
                    pass
        except OSError:
            pass

    return {
        "local_schedules": entries,
        "recent_runs": recent_runs,
        "note": (
            "Cloud-hosted schedules are managed in each provider's web dashboard: "
            "Claude Code (https://claude.ai/code/scheduled or `/schedule`), "
            "Antigravity Web Automations (https://antigravity.google), and "
            "ChatGPT / Codex Scheduled Tasks (https://chatgpt.com)."
        ),
    }


def uninstall_schedules(
    provider_filter: str,
    home: Path,
    dry_run: bool,
    skip_system_calls: bool = False,
) -> dict[str, Any]:
    targets = list(PROVIDERS) if provider_filter == "all" else [provider_filter]
    removed: list[dict[str, Any]] = []

    for provider in targets:
        # Antigravity sidecar
        if provider == "antigravity":
            ag_path = antigravity_sidecar_path(home)
            if ag_path.is_file():
                removed.append({"provider": "antigravity", "backend": "antigravity", "path": str(ag_path)})
                if not dry_run:
                    ag_path.unlink(missing_ok=True)
                    try:
                        ag_path.parent.rmdir()
                    except OSError:
                        pass

        # Codex App automation
        if provider == "codex":
            cx_path = codex_automation_path(home)
            if cx_path.is_file():
                removed.append({"provider": "codex", "backend": "codex-app", "path": str(cx_path)})
                if not dry_run:
                    cx_path.unlink(missing_ok=True)
                    try:
                        cx_path.parent.rmdir()
                    except OSError:
                        pass

        # launchd plist
        plist = launchd_plist_path(home, provider)
        if plist.is_file():
            removed.append({"provider": provider, "backend": "launchd", "path": str(plist)})
            if not dry_run:
                if not skip_system_calls and platform.system().lower() == "darwin":
                    uid = os.getuid() if hasattr(os, "getuid") else 501
                    subprocess.run(
                        ["launchctl", "bootout", f"gui/{uid}/{launchd_label(provider)}"],
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                plist.unlink(missing_ok=True)

        # runner script
        runner = runner_script_path(home, provider)
        if runner.is_file():
            removed.append({"provider": provider, "backend": "runner", "path": str(runner)})
            if not dry_run:
                runner.unlink(missing_ok=True)

        # crontab entry
        if not skip_system_calls:
            tag = f"# preheat:{provider}"
            existing = read_crontab()
            if tag in existing:
                new_text, did_remove = remove_crontab_tag(existing, tag)
                if did_remove:
                    removed.append({"provider": provider, "backend": "cron", "tag": tag})
                    if not dry_run:
                        write_crontab(new_text)

    return {"dry_run": dry_run, "removed": removed}


def main() -> int:
    parser = argparse.ArgumentParser(description="Install, inspect, or uninstall Preheat schedules.")
    parser.add_argument("--status", action="store_true", help="List active local Preheat schedules and recent runs")
    parser.add_argument("--uninstall", action="store_true", help="Remove local Preheat schedules")
    parser.add_argument(
        "--provider",
        choices=["claude", "codex", "antigravity", "all"],
        default="claude",
        help="Target AI provider (default: claude)",
    )
    parser.add_argument(
        "--backend",
        choices=list(BACKENDS),
        default=None,
        help="Scheduler backend to install",
    )
    parser.add_argument("--time", dest="fire_time", type=str, default=None, help="Preheat fire time HH:MM (24h)")
    parser.add_argument("--days", type=str, default="1-5", help="Cron days of week (default: 1-5)")
    parser.add_argument("--timezone", type=str, default=None, help="IANA timezone (auto-detected if omitted)")
    parser.add_argument("--prompt", type=str, default=None, help="Custom warm-up prompt")
    parser.add_argument("--model", type=str, default=None, help="Optional model override (default: haiku for claude CLI)")
    parser.add_argument("--dry-run", action="store_true", help="Preview changes without modifying files or OS schedulers")
    parser.add_argument("--home", type=Path, default=None, help="Override home directory (for testing)")
    parser.add_argument(
        "--skip-system-calls",
        action="store_true",
        help="Skip invoking launchctl/crontab (for testing)",
    )
    parser.add_argument("--json", action="store_true", help="Output machine-readable JSON")
    args = parser.parse_args()

    resolved_home = (args.home or Path.home()).expanduser()

    if args.status:
        out = inspect_status(resolved_home, skip_system_calls=args.skip_system_calls)
        print(json.dumps(out, indent=2))
        return 0

    if args.uninstall:
        out = uninstall_schedules(
            args.provider,
            resolved_home,
            dry_run=args.dry_run,
            skip_system_calls=args.skip_system_calls,
        )
        print(json.dumps(out, indent=2))
        return 0

    if args.provider == "all":
        parser.error("--provider all is only valid with --uninstall")
    if not args.backend:
        parser.error("--backend is required when installing a schedule")
    if not args.fire_time:
        parser.error("--time HH:MM is required when installing a schedule")

    mins = parse_hhmm(args.fire_time)
    hour, minute = divmod(mins, 60)
    days = parse_cron_days(args.days)
    tz_name = args.timezone or detect_iana_timezone()[0]

    default_prompt = (
        CLI_DEFAULT_PROMPT if args.backend in ("launchd", "cron", "windows-task") else DEFAULT_PROMPT
    )
    prompt = args.prompt or default_prompt

    out = install_schedule(
        provider=args.provider,
        backend=args.backend,
        hour=hour,
        minute=minute,
        days=days,
        tz_name=tz_name,
        prompt=prompt,
        model=args.model,
        home=resolved_home,
        dry_run=args.dry_run,
        skip_system_calls=args.skip_system_calls,
    )
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
