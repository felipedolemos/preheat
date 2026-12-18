# 🔥 preheat

**Preheat your 5-hour AI quota before you pour your coffee.**

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Agent Skills Compatible](https://img.shields.io/badge/Agent%20Skills-Claude%20Code%20%7C%20Codex%20%7C%20Antigravity-black)](#install)
[![Zero Dependencies](https://img.shields.io/badge/Dependencies-Zero%20(Python%203%20stdlib)-brightgreen)](#standalone-cli-usage)

---

## The Problem

Most subscription AI coding tools (**Claude Pro/Max**, **ChatGPT Plus/Codex**, **Google AI Pro/Ultra in Antigravity**) enforce a **5-hour rolling quota window** that only starts ticking when you send your **first message of the day**.

Start coding cold at **8:00 AM**, burn through your window by **10:30 AM**, and you're locked out until **1:00 PM** — right in the middle of peak morning flow.

```text
WITHOUT PREHEAT (cold start at 08:00, 5h window):
  08:00 ███████████ 10:30 [HIT LIMIT → locked out until 13:00] ░░░░░░ 13:00 ████
                         └── 2.5 hours dead right in peak flow

WITH PREHEAT (1 tiny ping at 05:30 = half of 5h window before 08:00):
  05:30 ▓────────── 08:00 ███████████ 10:30 [FRESH 100% RESET!] ████████████ 15:30
        └── preheat ping              └── zero downtime when you need it most
```

**`preheat`** is an open-source, cross-platform **Agent Skill** that automatically:
1. **Checks your plan** — verifies you're actually on a rolling-window subscription (and exits cleanly on pay-as-you-go API, Bedrock/Vertex, or Workspace shared-quota plans so you never waste credits).
2. **Learns when you start work** — inspects *timestamps only* (never prompt text!) from your local session history, filters out late-night coding past midnight, and applies the **half-window rule**:
   `preheat_time = workday_start − (window_hours / 2)`
3. **Schedules cloud-first** — prefers **cloud-hosted native schedulers first** so your 5:30 AM warm-up fires even while your laptop is closed/asleep, falling back to local automations or OS `launchd` / `cron` / Windows Task Scheduler only for always-on machines.

---

## Install

### Universal (Claude Code, Codex, Antigravity, Cursor, and more)
```bash
npx skills add felipedolemos/preheat
```

### Claude Code (Native Plugin Marketplace)
```text
/plugin marketplace add felipedolemos/preheat
/plugin install preheat@preheat
```

### Codex
```bash
# Via skills CLI (recommended)
npx skills add felipedolemos/preheat

# Or install directly into ~/.codex/skills
git clone https://github.com/felipedolemos/preheat.git /tmp/preheat \
  && mkdir -p ~/.codex/skills \
  && cp -R /tmp/preheat/skills/preheat ~/.codex/skills/preheat
```

### Antigravity
```bash
# Install globally for all workspaces
git clone https://github.com/felipedolemos/preheat.git /tmp/preheat \
  && mkdir -p ~/.gemini/config/skills \
  && cp -R /tmp/preheat/skills/preheat ~/.gemini/config/skills/preheat
```

---

## Usage

Once installed, just ask your agent:

- *"Preheat my 5-hour quota"*
- *"Set up preheat for Claude Code"*
- *"Analyze when I usually start coding and warm up my rolling window"*
- *"Check my preheat status"* / *"Remove preheat"*

### How the 3 Stages Work

#### Stage 1 — Plan Eligibility Gate
Before touching any scheduler, `preheat` inspects your environment (`scripts/detect_env.py`) and confirms your subscription actually uses a rolling hour-based quota window:

| Platform | Eligible (Rolling Window) | Automatically Skipped |
| :--- | :--- | :--- |
| **Claude Code** | Claude **Pro**, **Max** (5x / 20x), **Team** / **Enterprise** seats | `ANTHROPIC_API_KEY`, AWS Bedrock, Google Vertex AI, Microsoft Foundry |
| **Codex** | ChatGPT **Plus** / **Team** / **Pro** (when 5h rolling window applies) | `OPENAI_API_KEY` (pay-per-token API) |
| **Antigravity** | Personal Google Account on paid **Google AI Pro** or **Google AI Ultra** | Free / AI Plus (weekly), Workspace Team / PAYG (shared quota), GCP PAYG, Gemini Enterprise, BYOK `GEMINI_API_KEY` |

#### Stage 2 — Workday Pattern Discovery & The Half-Window Rule
`scripts/analyze_patterns.py` scans local timestamps from `~/.claude/`, `~/.codex/`, `~/.gemini/antigravity/brain/` (or optional `git log`) over the last 30 days:
- **Midnight-safe**: Activity between `00:00` and `03:59` (configurable via `--day-start-hour`) is attributed to the *previous* work night so late-night hacking doesn't skew your morning start time.
- **Anti-drift**: Automatically excludes prior `preheat` runs logged in `~/.preheat/runs.jsonl` so your schedule never creeps earlier over time.
- **Half-window math**: Computes `workday_start − (window_hours / 2)` rounded cleanly to 5 minutes, plus predicts your exact mid-morning reset time, cron expression, `CRON_TZ`, and RFC 5545 `RRULE`.
- **Smart workday detection**: Defaults to `Mon–Fri` and automatically includes Saturday/Sunday if you regularly code on weekends.

#### Stage 3 — Cloud-First, Native-First Scheduling

A local `cron` or Desktop App schedule won't fire at 5:30 AM if your laptop lid is closed (and catching up at 8:00 AM defeats the purpose). **`preheat` defaults to cloud-hosted native schedulers first:**

| Platform | #1 Cloud Scheduler (Laptop Closed / Asleep) | Local / Always-On Machine Fallback |
| :--- | :--- | :--- |
| **Claude Code** *(primary focus)* | **Cloud Scheduled Task** (`RemoteTrigger` / `/schedule` → `claude.ai/code/scheduled`) — runs on Anthropic cloud, shares your Pro/Max 5h pool, **no repo required**. | Claude Desktop Scheduled Task, or `launchd` / `cron` / Task Scheduler running `claude -p "Reply with OK." --model haiku --max-turns 1 --no-session-persistence` |
| **Antigravity** | **Cloud Automation (Hosted Remote Agents)** on Antigravity Web (`antigravity.google`) — included on personal **Google AI Pro & Ultra** (the exact plans with 5h resets!). | Local `sidecar.json` (`~/.gemini/config/sidecars/preheat-quota/sidecar.json` with `CRON_TZ` + `--reuse-conversation`), or OS `launchd`/`cron` |
| **Codex** | **Codex Cloud / ChatGPT Scheduled Task** (`chatgpt.com` → Scheduled) — runs on OpenAI cloud *(verify once at `chatgpt.com/codex/settings/usage` that your tier shares the Codex 5h timer)*. | Codex App Automation (`~/.codex/automations/preheat/automation.toml`), or headless `codex exec` via `cron`/`launchd` on an always-on machine or VPS |

> **Why not Claude Code `/loop`?** Session-scoped `/loop` / `CronCreate` tasks stop when your terminal closes and auto-expire after 3 days.
> **Why not GitHub Actions + API keys?** `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, and `GEMINI_API_KEY` bill per token on API plans and do **not** start your consumer subscription's 5-hour rolling window.

---

## Privacy & Safety Design

- **Zero dependencies**: Pure Python 3 standard library (`3.9+`). Nothing to `pip install` or `npm install`.
- **Timestamps only**: `analyze_patterns.py` never reads, stores, or outputs your prompt text, code, or responses.
- **Zero credential access**: `detect_env.py` never reads or prints API keys, OAuth tokens, or cookies.
- **Empty working directory**: Local CLI runners execute inside `~/.preheat/workdir` so they never load giant repos, `CLAUDE.md`, or `AGENTS.md` files on a warm-up ping.
- **Explicit confirmation & reversible**: Always previews schedules before writing (`--dry-run`), never auto-enables Antigravity's `user_config.json`, and supports clean one-command `--uninstall`.

---

## Standalone CLI Usage

You can also run the bundled scripts directly from your terminal:

```bash
# 1. Inspect environment & plan hints
python3 skills/preheat/scripts/detect_env.py

# 2. Analyze your last 30 days of local agent timestamps
python3 skills/preheat/scripts/analyze_patterns.py --provider claude --window-hours 5

# Or calculate manually for an 8:00 AM Mon-Fri workday
python3 skills/preheat/scripts/analyze_patterns.py --start-time 08:00 --days-of-week 1-5 --window-hours 5

# 3. Preview schedule installation (dry run)
python3 skills/preheat/scripts/install_schedule.py \
  --provider claude \
  --backend claude-cloud \
  --time 05:30 \
  --days 1-5 \
  --dry-run

# Check active local schedules & recent runs
python3 skills/preheat/scripts/install_schedule.py --status

# Cleanly remove local schedules
python3 skills/preheat/scripts/install_schedule.py --uninstall --provider all
```

---

## FAQ

**Does this bypass rate limits?**
No. `preheat` strictly uses your own authenticated official CLI or built-in platform scheduler to send one standard prompt (either `"Reply with OK."` or a morning check-in you choose) within your provider's normal documented quota mechanics.

**What if my laptop is asleep at 5:30 AM?**
`preheat` prefers **cloud-hosted native schedulers** first so your laptop can stay completely closed:
- **Claude Code**: **Cloud Scheduled Tasks** (`RemoteTrigger` / `/schedule` at `claude.ai/code/scheduled`) — works on Pro, Max, Team, and Enterprise with no repo required.
- **Antigravity**: **Cloud Automations (Hosted Remote Agents)** on Antigravity Web (`antigravity.google`) — included on personal Google AI Pro & Ultra.
- **Codex**: **Codex Cloud / ChatGPT Scheduled Tasks** on `chatgpt.com` (verify once at `chatgpt.com/codex/settings/usage`, or run `codex exec` via `cron` on an always-on machine/VPS).
*(For local macOS `launchd` jobs on a plugged-in Mac, you can also pair it with `pmset repeat wakeorpoweron`.)*

**Can I run this in GitHub Actions instead?**
No — GitHub Actions workflows use API keys (`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY`), which are pay-as-you-go and do **not** start consumer subscription 5-hour rolling windows. Use each platform's built-in cloud scheduler instead.

**Will this eat into my weekly quota?**
The default ping uses `"Reply with OK."` from an empty `~/.preheat/workdir` (and `--model haiku --max-turns 1 --no-session-persistence` on Claude Code CLI), consuming virtually zero tokens per day.

**Can I make the warm-up prompt actually useful?**
Yes! Pass `--prompt "..."` (or tell the agent during setup) to turn your morning preheat into a lightweight morning briefing or repo check-in while starting your 5-hour clock at the same time.

---

## Running Tests

```bash
python3 -m unittest discover -s tests -v
```

## License

[MIT](LICENSE) © 2026 Felipe Lemos
