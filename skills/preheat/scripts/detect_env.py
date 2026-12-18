#!/usr/bin/env python3
"""Stage 1: Safe, read-only environment and plan eligibility detector for Preheat.

Inspects OS, IANA timezone, installed agent CLIs (Claude Code, Codex, Antigravity),
local config/history directories, and non-secret plan indicators.
Never prints, logs, or exports API keys, OAuth tokens, emails, or prompt contents.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any


COMMON_BIN_DIRS = [
    Path.home() / ".local" / "bin",
    Path.home() / ".claude" / "local",
    Path.home() / ".npm-global" / "bin",
    Path("/opt/homebrew/bin"),
    Path("/usr/local/bin"),
]


def detect_os() -> str:
    sys_name = platform.system().lower()
    if sys_name == "darwin":
        return "macos"
    if sys_name == "linux":
        return "linux"
    if sys_name == "windows":
        return "windows"
    return sys_name or "unknown"


def detect_iana_timezone() -> tuple[str, bool]:
    """Return (timezone_string, is_iana)."""
    tz_env = os.environ.get("TZ", "").strip().lstrip(":")
    if tz_env and ("/" in tz_env or tz_env in {"UTC", "Etc/UTC"}):
        return tz_env, True

    # macOS and Linux symlink /etc/localtime -> .../zoneinfo/<Region/City>
    localtime = Path("/etc/localtime")
    if localtime.exists():
        try:
            resolved = os.path.realpath(str(localtime))
            for marker in ("zoneinfo/posix/", "zoneinfo/right/", "zoneinfo/"):
                if marker in resolved:
                    candidate = resolved.split(marker, 1)[1].strip("/")
                    if candidate and ("/" in candidate or candidate in {"UTC", "GMT"}):
                        return candidate, True
        except OSError:
            pass

    # Debian/Ubuntu /etc/timezone
    etc_tz = Path("/etc/timezone")
    if etc_tz.is_file():
        try:
            candidate = etc_tz.read_text(encoding="utf-8").strip()
            if candidate and ("/" in candidate or candidate in {"UTC", "GMT"}):
                return candidate, True
        except OSError:
            pass

    # Fallback to local tzname/offset
    now = datetime.now().astimezone()
    tzname = now.tzname() or "UTC"
    return tzname, tzname in {"UTC", "Etc/UTC"}


def find_binary(name: str) -> str | None:
    found = shutil.which(name)
    if found:
        return found
    for directory in COMMON_BIN_DIRS:
        candidate = directory / name
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    return None


def detect_active_agent() -> str | None:
    if os.environ.get("ANTIGRAVITY_CONVERSATION_ID") or os.environ.get("ANTIGRAVITY_LS_ADDRESS"):
        return "antigravity"
    if os.environ.get("CLAUDECODE") or os.environ.get("CLAUDE_CODE_ENTRYPOINT"):
        return "claude"
    if os.environ.get("CODEX_THREAD_ID") or os.environ.get("CODEX_SANDBOX") or os.environ.get("CODEX_CI"):
        return "codex"
    return None


def os_scheduler_backend(os_name: str) -> str:
    if os_name == "macos":
        return "launchd"
    if os_name == "windows":
        return "windows-task"
    return "cron"


def safe_claude_auth_hint(claude_bin: str | None) -> dict[str, Any]:
    """Run `claude auth status` if available and extract only safe non-secret fields."""
    if not claude_bin:
        return {}
    try:
        proc = subprocess.run(
            [claude_bin, "auth", "status"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return {}

    raw = (proc.stdout or "").strip()
    if not raw:
        return {}

    hint: dict[str, Any] = {}
    # Try JSON output first
    try:
        data = json.loads(raw)
        if isinstance(data, dict):
            for safe_key in ("loggedIn", "authMethod", "subscriptionType", "plan", "billingType"):
                val = data.get(safe_key)
                if isinstance(val, (bool, str, int)):
                    hint[safe_key] = val
            return hint
    except json.JSONDecodeError:
        pass

    # Fallback: scan text for safe auth/plan keywords only (never echo raw output)
    lower = raw.lower()
    if "claude.ai" in lower or "oauth" in lower:
        hint["authMethod"] = "claude.ai"
    elif "api" in lower and "key" in lower:
        hint["authMethod"] = "api_key"
    for tier in ("max", "pro", "team", "enterprise"):
        if re.search(rf"\b{tier}\b", lower):
            hint["planHint"] = tier
            break
    return hint


def inspect_claude(home: Path, os_name: str, check_cli: bool) -> dict[str, Any]:
    claude_dir = home / ".claude"
    projects_dir = claude_dir / "projects"
    history_file = claude_dir / "history.jsonl"
    cli_path = find_binary("claude")

    payg_vars = [
        var
        for var in (
            "ANTHROPIC_API_KEY",
            "CLAUDE_CODE_USE_BEDROCK",
            "CLAUDE_CODE_USE_VERTEX",
            "CLAUDE_CODE_USE_FOUNDRY",
        )
        if os.environ.get(var)
    ]

    auth_hint = safe_claude_auth_hint(cli_path) if check_cli else {}

    has_history = history_file.is_file() or (
        projects_dir.is_dir() and any(projects_dir.glob("*/*.jsonl"))
    )

    if payg_vars:
        eligibility = "likely_ineligible_payg"
        reason = (
            f"Pay-as-you-go / cloud provider environment variable(s) active: {', '.join(payg_vars)}. "
            "API/Bedrock/Vertex/Foundry billing does not use a 5-hour rolling window."
        )
    elif auth_hint.get("authMethod") in ("claude.ai", "oauth") or auth_hint.get("subscriptionType"):
        eligibility = "likely_eligible_subscription"
        reason = "Claude.ai subscription authentication detected (typically uses a 5-hour rolling window)."
    elif cli_path or claude_dir.is_dir():
        eligibility = "unknown_confirm_with_user"
        reason = "Claude Code installation detected; confirm whether you are on Pro/Max/Team (5h window) or pay-as-you-go API."
    else:
        eligibility = "not_detected"
        reason = "Claude Code CLI and ~/.claude directory were not found on this machine."

    return {
        "detected": bool(cli_path or claude_dir.is_dir()),
        "cli_path": cli_path,
        "config_dir": str(claude_dir),
        "config_dir_exists": claude_dir.is_dir(),
        "history_found": has_history,
        "non_eligible_env_vars": payg_vars,
        "auth_hint": auth_hint,
        "default_window_hours": 5.0,
        "eligibility_hint": eligibility,
        "reason": reason,
        "needs_user_confirmation": True,
        "recommended_backends": ["claude-cloud", "claude-desktop", os_scheduler_backend(os_name)],
    }


def inspect_codex(home: Path, os_name: str) -> dict[str, Any]:
    codex_home = Path(os.environ.get("CODEX_HOME", str(home / ".codex"))).expanduser()
    sessions_dir = codex_home / "sessions"
    history_file = codex_home / "history.jsonl"
    auth_file = codex_home / "auth.json"
    cli_path = find_binary("codex")

    payg_vars = [var for var in ("OPENAI_API_KEY",) if os.environ.get(var)]
    auth_mode_hint: str | None = None

    if auth_file.is_file():
        try:
            raw_auth = json.loads(auth_file.read_text(encoding="utf-8"))
            if isinstance(raw_auth, dict):
                # Inspect ONLY safe mode/key structure, never token values
                mode = raw_auth.get("auth_mode")
                if isinstance(mode, str) and mode.lower() in {"chatgpt", "oauth", "api_key", "apikey"}:
                    auth_mode_hint = mode.lower()
                elif "tokens" in raw_auth and raw_auth.get("tokens"):
                    auth_mode_hint = "chatgpt"
                elif raw_auth.get("OPENAI_API_KEY"):
                    auth_mode_hint = "api_key"
        except (OSError, json.JSONDecodeError):
            pass

    has_history = history_file.is_file() or (
        sessions_dir.is_dir() and any(sessions_dir.rglob("rollout-*.jsonl"))
    )

    if payg_vars and auth_mode_hint != "chatgpt":
        eligibility = "likely_ineligible_payg"
        reason = "OPENAI_API_KEY is active (API pay-as-you-go billing does not have a 5-hour rolling window)."
    elif auth_mode_hint == "api_key":
        eligibility = "likely_ineligible_payg"
        reason = "Codex auth.json indicates API key mode (pay-per-token billing, no 5-hour rolling window)."
    elif auth_mode_hint in {"chatgpt", "oauth"}:
        eligibility = "likely_eligible_subscription"
        reason = "ChatGPT OAuth authentication detected; confirm whether your ChatGPT plan uses a 5-hour rolling window."
    elif cli_path or codex_home.is_dir():
        eligibility = "unknown_confirm_with_user"
        reason = "Codex directory/CLI detected; confirm whether you use a ChatGPT subscription (5h window) or OpenAI API key."
    else:
        eligibility = "not_detected"
        reason = "Codex CLI and ~/.codex directory were not found on this machine."

    return {
        "detected": bool(cli_path or codex_home.is_dir()),
        "cli_path": cli_path,
        "config_dir": str(codex_home),
        "config_dir_exists": codex_home.is_dir(),
        "history_found": has_history,
        "non_eligible_env_vars": payg_vars,
        "auth_mode_hint": auth_mode_hint,
        "default_window_hours": 5.0,
        "eligibility_hint": eligibility,
        "reason": reason,
        "needs_user_confirmation": True,
        "recommended_backends": ["codex-cloud", "codex-app", os_scheduler_backend(os_name)],
    }


def inspect_antigravity(home: Path, os_name: str) -> dict[str, Any]:
    config_dir = home / ".gemini" / "config"
    app_data_dir = home / ".gemini" / "antigravity"
    brain_dir = app_data_dir / "brain"
    cli_path = find_binary("agy")

    payg_vars = [var for var in ("GEMINI_API_KEY",) if os.environ.get(var)]
    has_history = brain_dir.is_dir() and any(brain_dir.iterdir())
    detected = bool(cli_path or config_dir.is_dir() or app_data_dir.is_dir())

    if payg_vars:
        eligibility = "likely_ineligible_payg"
        reason = (
            "GEMINI_API_KEY is set (BYOK API usage has no 5-hour rolling reset). "
            "If you actually use a personal Google AI Pro/Ultra subscription in Antigravity, confirm manually."
        )
    elif detected:
        eligibility = "unknown_confirm_with_user"
        reason = (
            "Antigravity detected. Only personal Google AI Pro (paid) and Google AI Ultra plans have 5-hour rolling resets. "
            "Free/AI Plus (weekly), Workspace Team/PAYG (shared quota), GCP PAYG, and Gemini Enterprise do NOT."
        )
    else:
        eligibility = "not_detected"
        reason = "Antigravity CLI and ~/.gemini/antigravity were not found on this machine."

    return {
        "detected": detected,
        "cli_path": cli_path,
        "config_dir": str(config_dir),
        "app_data_dir": str(app_data_dir),
        "config_dir_exists": config_dir.is_dir() or app_data_dir.is_dir(),
        "history_found": has_history,
        "non_eligible_env_vars": payg_vars,
        "default_window_hours": 5.0,
        "eligibility_hint": eligibility,
        "reason": reason,
        "needs_user_confirmation": True,
        "recommended_backends": ["antigravity-cloud", "antigravity", os_scheduler_backend(os_name)],
    }


def collect_report(home: Path | None = None, check_cli: bool = True) -> dict[str, Any]:
    resolved_home = (home or Path.home()).expanduser()
    os_name = detect_os()
    tz_name, tz_is_iana = detect_iana_timezone()
    active_agent = detect_active_agent()

    return {
        "os": os_name,
        "timezone": tz_name,
        "timezone_is_iana": tz_is_iana,
        "active_agent": active_agent,
        "os_scheduler_backend": os_scheduler_backend(os_name),
        "providers": {
            "claude": inspect_claude(resolved_home, os_name, check_cli=check_cli),
            "codex": inspect_codex(resolved_home, os_name),
            "antigravity": inspect_antigravity(resolved_home, os_name),
        },
    }


def format_human(report: dict[str, Any]) -> str:
    lines = [
        "Preheat — Environment Detection Report",
        "======================================",
        f"OS:           {report['os']}",
        f"Timezone:     {report['timezone']} ({'IANA' if report['timezone_is_iana'] else 'non-IANA fallback'})",
        f"Active Agent: {report['active_agent'] or 'unknown (CLI / external shell)'}",
        "",
        "Providers:",
    ]
    for name, info in report["providers"].items():
        status = "DETECTED" if info["detected"] else "not found"
        lines.append(f"  - {name:<12} [{status}]  hint={info['eligibility_hint']}")
        if info["detected"]:
            lines.append(f"      CLI:      {info['cli_path'] or 'not in PATH'}")
            lines.append(f"      History:  {'found' if info['history_found'] else 'none found'}")
            lines.append(f"      Backends: {', '.join(info['recommended_backends'])}")
            lines.append(f"      Note:     {info['reason']}")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Safely detect OS, timezone, installed AI agent platforms, and rolling-window plan indicators."
    )
    parser.add_argument("--json", action="store_true", help="Output machine-readable JSON")
    parser.add_argument("--home", type=Path, default=None, help="Override home directory (for testing)")
    parser.add_argument(
        "--no-cli-check",
        action="store_true",
        help="Skip invoking external CLI status commands (e.g. `claude auth status`)",
    )
    args = parser.parse_args()

    report = collect_report(home=args.home, check_cli=not args.no_cli_check)
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(format_human(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
