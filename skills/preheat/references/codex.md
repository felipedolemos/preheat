# Codex — Preheat Reference

OpenAI Codex (Codex CLI & Codex Desktop App) uses a **5-hour rolling quota window** (alongside weekly caps) on eligible ChatGPT subscription plans such as ChatGPT Plus and Business/Team.

---

## 1. Plan Eligibility

| Auth Mode / Plan | 5-Hour Rolling Window? | Preheat Recommended? |
| :--- | :--- | :--- |
| **ChatGPT Plus** (OAuth via Codex login) | Yes (`5h` rolling + weekly limit) | **Yes** |
| **ChatGPT Business / Team / Pro** (when subject to rolling 5h window) | Confirm current plan limits | **Yes** (if 5h window applies) |
| **OpenAI API Key** (`OPENAI_API_KEY`, pay-as-you-go) | No (per-token API billing) | **No — skip** |

### How to Check
- `detect_env.py` inspects whether `OPENAI_API_KEY` is active and checks the non-secret auth mode in `~/.codex/auth.json` (never reading or printing token values).
- Always confirm with the user whether their ChatGPT subscription currently enforces a 5-hour rolling window before installing a schedule.

---

## 2. Scheduling Options (Best → Fallback)

### Option A: Native Codex App Automation (`~/.codex/automations/preheat/automation.toml`)

If the user runs the **Codex Desktop App** on a machine that is awake at preheat time:

```bash
# Preview first
python3 <skill_dir>/scripts/install_schedule.py \
  --provider codex \
  --backend codex-app \
  --time 05:30 \
  --days 1-5 \
  --timezone America/Sao_Paulo \
  --dry-run

# Create ~/.codex/automations/preheat/automation.toml
python3 <skill_dir>/scripts/install_schedule.py \
  --provider codex \
  --backend codex-app \
  --time 05:30 \
  --days 1-5 \
  --timezone America/Sao_Paulo
```

#### Generated `automation.toml`
```toml
version = 1

[automation]
name = "Preheat 5h Quota Window"
cwd = "/Users/<you>/.preheat/workdir"
schedule = "RRULE:FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR;BYHOUR=5;BYMINUTE=30"

[prompt]
content = """
Preheat check-in: reply with OK and take no other actions.
"""
```

**Important Notes for Codex Desktop App:**
- Open the **Codex App → Automations** sidebar (or restart the Codex App) after creating `automation.toml` so the app syncs and shows **`Preheat 5h Quota Window`** in its UI.
- If your Codex App version manages automations exclusively through the UI registry, you can also click **New Automation** in the sidebar and paste the generated schedule and prompt.
- Requires the computer to be awake and the Codex App running.

---

### Option B: Local OS Scheduler (`launchd` / `cron` / Task Scheduler) via `codex exec`

Best for Codex CLI users or headless execution without keeping the desktop app open:

```bash
# Preview first
python3 <skill_dir>/scripts/install_schedule.py \
  --provider codex \
  --backend launchd \
  --time 05:30 \
  --days 1-5 \
  --timezone America/Sao_Paulo \
  --dry-run

# Install (use --backend cron on Linux, --backend windows-task on Windows)
python3 <skill_dir>/scripts/install_schedule.py \
  --provider codex \
  --backend launchd \
  --time 05:30 \
  --days 1-5 \
  --timezone America/Sao_Paulo
```

#### What the Installer Generates
1. **Empty working directory**: `~/.preheat/workdir` — prevents `codex exec` from loading large repo `AGENTS.md` files or scanning a workspace.
2. **Runner script**: `~/.preheat/run-codex.sh`:
   - Resolves the absolute path to `codex`.
   - Executes `codex exec --skip-git-repo-check "Reply with OK."` from `~/.preheat/workdir` (falls back cleanly if CLI flags differ across Codex versions).
   - Logs timestamp, duration, and exit code to `~/.preheat/logs/codex.log` and `~/.preheat/runs.jsonl`.
3. **OS Scheduler**:
   - **macOS**: `~/Library/LaunchAgents/dev.preheat.codex.plist`
   - **Linux**: Managed `# preheat:codex` crontab entry
   - **Windows**: Task Scheduler setup snippet

---

## 3. Verification & Troubleshooting

1. **Smoke-test the runner manually**:
   ```bash
   ~/.preheat/run-codex.sh && tail -n 5 ~/.preheat/logs/codex.log
   ```
2. **Verify schedule status**:
   ```bash
   python3 <skill_dir>/scripts/install_schedule.py --status
   ```
3. **Uninstall**:
   ```bash
   python3 <skill_dir>/scripts/install_schedule.py --uninstall --provider codex
   ```
