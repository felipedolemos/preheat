---
name: preheat
description: >-
  Preheat rolling 5-hour AI quota windows before your workday starts so your
  limit resets mid-morning instead of locking you out at peak flow. Use when
  the user wants to warm up, preheat, shift, or schedule their 5-hour rate-limit
  window for Claude Code, Codex, or Antigravity, analyze their workday start
  patterns, or manage/remove an existing preheat schedule.
license: MIT
metadata:
  author: felipedolemos
  version: "1.0.0"
  platforms:
    - claude-code
    - codex
    - antigravity
---

# Preheat — Warm Up Your Rolling AI Quota Before Work

Rolling 5-hour quota windows (Claude Pro/Max, ChatGPT Plus/Codex, Google AI Pro/Ultra in Antigravity) start counting on your **first message of the day**. If you start coding at 8:00 AM and hit your limit at 10:30 AM, you sit locked out until 1:00 PM.

**Preheat** solves this in 3 stages:
1. **Plan Eligibility Check** — Verify whether your plan actually uses a rolling hour-based quota window (exits cleanly on API / pay-as-you-go / Workspace shared-quota plans).
2. **Workday Pattern Discovery** — Analyze local session timestamps (timestamps only; never prompt content) to detect when you typically start working and calculate the optimal preheat time using the **half-window rule**:
   `preheat_time = workday_start - (window_hours / 2)`
   *(Example: 8:00 AM start + 5h window → 5:30 AM preheat → fresh reset at 10:30 AM.)*
3. **Cloud-First Native Schedule Setup** — Prefer **cloud-hosted native schedulers first** so the 5:30 AM warm-up fires reliably even when your laptop is closed/asleep, falling back to local native automations or OS `launchd`/`cron`/Task Scheduler only for always-on machines.

---

## Quick Router

Identify the user's intent first:
- **Set up / configure preheat** (default) → Follow **Stage 1 → Stage 2 → Stage 3** below.
- **Check status** → Run `python3 scripts/install_schedule.py --status` and also check native cloud/app schedules (Claude Code `RemoteTrigger` / `/schedule`, Antigravity Automations, Codex Automations).
- **Adjust / recalculate time** → Jump to **Stage 2** (re-run pattern analysis or accept a manual start time) and update the schedule in **Stage 3**.
- **Disable / uninstall** → Jump to **Uninstall / Cleanup** at the bottom.

Resolve all script paths relative to this skill's directory (the folder containing this `SKILL.md`).

---

## Stage 1: Identify Platform & Verify Rolling-Window Plan

Run the read-only environment inspector first:

```bash
python3 <skill_dir>/scripts/detect_env.py --json
```

This safely inspects OS, IANA timezone, installed CLIs (`claude`, `codex`, `agy`), config directories, and non-secret plan indicators (it never prints tokens or API keys).

### Confirm Target Platform(s) & Plan Eligibility

If multiple supported platforms are detected, ask which one(s) the user wants to preheat. Then verify that the user's plan actually has a rolling hour-based quota window:

| Platform | Eligible (Rolling Window) | Not Eligible (Skip Preheat) | Reference |
| :--- | :--- | :--- | :--- |
| **Claude Code** | Claude **Pro**, **Max** (5x / 20x), **Team** / **Enterprise** subscription seats (`5h` rolling window) | Pay-as-you-go `ANTHROPIC_API_KEY`, AWS Bedrock, Google Vertex AI, Microsoft Foundry | [references/claude-code.md](./references/claude-code.md) |
| **Codex** | ChatGPT **Plus** / **Team** / **Pro** plans with a `5h` rolling window | Pay-as-you-go `OPENAI_API_KEY` | [references/codex.md](./references/codex.md) |
| **Antigravity** | Personal Google Account on paid **Google AI Pro** or **Google AI Ultra** (`5h` + weekly resets) | Free / AI Plus (weekly only), Google Workspace Team Standard / Premium / PAYG (shared quota, no 5h reset), GCP PAYG, Gemini Enterprise, BYOK `GEMINI_API_KEY` | [references/antigravity.md](./references/antigravity.md) |
| **Other / Custom** | Any provider with a rolling $N$-hour window | Pay-per-token or fixed-clock daily/weekly resets | Ask user for window length in hours |

**Important gate:**
- Always **confirm the user's plan** unless it is already unambiguously stated or detected as ineligible.
- If the user is on a **non-eligible plan** (e.g., pay-as-you-go API, Bedrock/Vertex, Antigravity Workspace Team/PAYG, or Free weekly-only), **stop here**, explain clearly why preheating won't help and would only waste tokens/credits, and do **not** create any schedule (unless they explicitly override with a custom rolling window).

---

## Stage 2: Analyze Workday Start Patterns & Calculate Preheat Time

Run the privacy-first pattern analyzer (reads **timestamps only**, never prompt contents):

```bash
python3 <skill_dir>/scripts/analyze_patterns.py --provider <claude|codex|antigravity|all> --window-hours 5 --json
```

Useful flags:
- `--days 30` — lookback window (default: 30 days)
- `--day-start-hour 4` — treats late-night coding (`00:00–03:59`) as the previous evening so it does not skew morning start times
- `--window-hours 5` — rolling window duration in hours (default: `5`)
- `--offset-ratio 0.5` — fraction of the window to preheat early (default: `0.5`, i.e., 2h 30m before start for a 5h window)
- `--strategy median|p25` — `median` (default, balanced) or `p25` (earlier coverage for variable mornings)
- `--start-time HH:MM` — manual override if no history exists or the user already knows their start time (e.g., `--start-time 08:00 --days-of-week 1-5`)
- `--include-git` — also check git commit timestamps in the current repo if agent logs are sparse

### Fallback When Local History Is Sparse (< 3 active days)

If fewer than 3 workdays are found:
1. Optionally retry with `--provider all` or `--include-git` (if inside a git repo).
2. Otherwise, ask the user two brief questions:
   - What time do you usually start working? (e.g., `08:00`, `09:00`)
   - Which days of the week? (e.g., `Mon–Fri` or `Every day`)
3. Re-run `analyze_patterns.py --start-time <HH:MM> --days-of-week <1-5|0-6> --window-hours <N>` to produce the exact cron, `CRON_TZ`, `RRULE`, and visual timeline.

### Present the Proposal & Get Confirmation

Before creating any schedule, present a concise summary showing:
- **Detected typical workday start** (with sample size, median vs. p25, and timezone)
- **Active days** (e.g., `Mon–Fri` or `Daily`)
- **Calculated preheat time** (`start - window/2`) and **predicted mid-morning reset time** (`preheat + window`)
- **ASCII timeline** from `analyze_patterns.py`
- **Recommended scheduler backend** — **always default to cloud-hosted scheduling first** unless the user says they run an always-on machine (desktop, home server, VPS) or explicitly prefers local execution. Ask: *"Will your computer typically be asleep or closed at `<preheat_time>`?"* (If yes → use a **cloud** backend so it never misses a morning!)
- **Warm-up prompt choice**:
  - *Minimal ping (default)*: `"Reply with OK."` — virtually zero token/weekly-cap impact
  - *Useful morning check-in (optional)*: e.g., a quick 3-bullet summary of open tasks or git status

Ask the user to confirm or tweak the time, days, prompt, or scheduling backend before proceeding to Stage 3.

---

## Stage 3: Install the Preheat Schedule (Cloud-First, Native-First)

Read the platform-specific reference file for the user's chosen platform before executing Stage 3:

- **Claude Code** → Read [references/claude-code.md](./references/claude-code.md)
- **Codex** → Read [references/codex.md](./references/codex.md)
- **Antigravity** → Read [references/antigravity.md](./references/antigravity.md)

### Why Cloud-First Matters

A local `cron`, `launchd`, or Desktop App schedule **cannot fire at 5:30 AM if your laptop lid is closed**. Catch-up runs on wake at 8:00 AM defeat the entire point of preheating. Always prefer a **cloud-hosted native scheduler** first, and reserve local schedulers for always-on desktops, servers, or explicit local preference.

> **Do NOT suggest GitHub Actions + API keys** (`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY`) as a cloud workaround — API keys are pay-as-you-go and do **not** start consumer subscription 5-hour rolling windows.

### Scheduler Priority Order

1. **Claude Code (Primary Focus)**
   - **#1 Best (Cloud, Sleep-Proof) — Native Cloud Scheduled Task (`RemoteTrigger` / `/schedule`)**: Runs on Anthropic's cloud (`claude.ai/code/scheduled`) even when your laptop is completely shut down. Available on Pro, Max, Team, and Enterprise, shares the exact same 5-hour rolling quota pool, and does **not** require attaching a repository. Use `RemoteTrigger` directly if available, or run `install_schedule.py --provider claude --backend claude-cloud` to produce the exact `/schedule` command.
   - **#2 (Local, Always-On Machine) — Claude Desktop Local Scheduled Task**: For desktops kept awake with Claude Desktop open.
   - **#3 (Local, Always-On Machine / Server) — OS Scheduler (`launchd` / `cron` / Task Scheduler)** via `scripts/install_schedule.py --provider claude --backend <launchd|cron|windows-task>`: Runs `claude -p "Reply with OK." --model haiku --max-turns 1 --no-session-persistence` from an empty `~/.preheat/workdir`.
   - **Never use `/loop` or `CronCreate`** for morning preheating — those are session-scoped (stop when the terminal exits and expire after 3 days).

2. **Antigravity**
   - **#1 Best (Cloud, Sleep-Proof) — Native Cloud Automation (Hosted Remote Agents on Antigravity Web)**: Available on personal **Google AI Pro** and **Google AI Ultra** (the exact plans with 5-hour rolling resets!). Runs in Google's cloud Remote Agents environment on `antigravity.google` even when your laptop is closed. Run `install_schedule.py --provider antigravity --backend antigravity-cloud` to output the exact setup payload and prompt for Antigravity Web `/automation`.
   - **#2 (Local, Always-On Machine) — Native Local Scheduled Automation (`sidecar.json`)**: Create `~/.gemini/config/sidecars/preheat-quota/sidecar.json` via `scripts/install_schedule.py --provider antigravity --backend antigravity` (`"builtin": "schedule"`, `CRON_TZ=<IANA>`, `--reuse-conversation`, `"restart_policy": "always"`).
   - **Guardrail**: Never edit `user_config.json` to auto-enable a local sidecar. Always instruct the user to enable **`Preheat 5h Quota Window`** in `[Open Automations Dashboard](sidecar://dashboard)`.

3. **Codex**
   - **#1 (Cloud, Sleep-Proof) — Codex Cloud / ChatGPT Scheduled Task**: Runs on OpenAI's cloud (`chatgpt.com` → **Scheduled** / Codex Cloud) while your laptop is closed. Run `install_schedule.py --provider codex --backend codex-cloud` to output the exact schedule and prompt. **Verification note:** Because OpenAI has occasionally separated standard ChatGPT chat limits from Codex limits across tiers, tell the user to confirm once at `chatgpt.com/codex/settings/usage` after the first cloud run that the Codex 5-hour timer started.
   - **#2 (Local, Always-On Machine) — Native Codex App Automation**: Create `~/.codex/automations/preheat/automation.toml` via `scripts/install_schedule.py --provider codex --backend codex-app` (requires computer awake + Codex App running).
   - **#3 (Local / Always-On Server / VPS) — OS Scheduler (`launchd` / `cron` / Task Scheduler)** via `scripts/install_schedule.py --provider codex --backend <launchd|cron|windows-task>`: Runs headless `codex exec` from `~/.preheat/workdir` (most reliable fallback if Codex Cloud scheduled triggers aren't available on the user's tier).

### Always Dry-Run First When Installing Local Files

Before writing local scheduler files, preview with `--dry-run`:

```bash
python3 <skill_dir>/scripts/install_schedule.py \
  --provider <claude|codex|antigravity> \
  --backend <claude-cloud|antigravity-cloud|codex-cloud|antigravity|codex-app|launchd|cron|windows-task> \
  --time <HH:MM> \
  --days <1-5|0-6|...> \
  --timezone <IANA_TZ> \
  --dry-run
```

Once confirmed, re-run without `--dry-run`, verify installation with `--status`, and show the user:
- Exact firing schedule and timezone
- Where logs or runs can be checked
- How to pause, edit, or uninstall anytime

---

## Uninstall / Cleanup

When the user asks to disable or remove `preheat`:
1. Check active local schedules:
   ```bash
   python3 <skill_dir>/scripts/install_schedule.py --status
   ```
2. Remove local schedules cleanly:
   ```bash
   python3 <skill_dir>/scripts/install_schedule.py --uninstall --provider <claude|codex|antigravity|all>
   ```
3. For **Claude Code Cloud Scheduled Tasks**: delete or disable the task via `RemoteTrigger` (if available), `/schedule`, or `claude.ai/code/scheduled`.
4. For **Antigravity**: disable/remove **Preheat 5h Quota Window** in `[Open Automations Dashboard](sidecar://dashboard)` (and remove `~/.gemini/config/sidecars/preheat-quota/`).
5. For **Codex App**: remove `~/.codex/automations/preheat/` and refresh the Automations sidebar.
