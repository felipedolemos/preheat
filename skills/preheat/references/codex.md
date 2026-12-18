# Codex — Preheat Reference

OpenAI Codex (Codex CLI, Codex Desktop App, and Codex Cloud) enforces a **5-hour rolling quota window** (alongside weekly caps) on eligible ChatGPT subscription plans such as ChatGPT Plus and Business Standard.

---

## 1. Plan Eligibility

| Auth Mode / Plan | 5-Hour Rolling Window? | Preheat Recommended? |
| :--- | :--- | :--- |
| **ChatGPT Plus** (OAuth via Codex login) | Yes (`5h` rolling + weekly limit) | **Yes** |
| **ChatGPT Business Standard / Team** | Yes (`5h` rolling + weekly limit) | **Yes** |
| **ChatGPT Pro** | Often uses expanded weekly limits rather than strict 5h caps — verify in usage settings | **Verify first** |
| **OpenAI API Key** (`OPENAI_API_KEY`, pay-as-you-go) | No (per-token API billing) | **No — skip** |

### How to Check
- `detect_env.py` inspects whether `OPENAI_API_KEY` is active and checks the non-secret auth mode in `~/.codex/auth.json` (never reading or printing token values).
- Always confirm with the user whether their ChatGPT subscription currently displays a 5-hour rolling window at `https://chatgpt.com/codex/settings/usage`.

---

## 2. Scheduling Options (Cloud-First → Always-On Local Fallback)

### Option A (Cloud, Sleep-Proof): Codex Cloud / ChatGPT Scheduled Task

**Why try Cloud first for laptop users:**
- Local Codex App automations (`~/.codex/automations/`) require your laptop to be **awake and the app running** at 5:30 AM.
- **ChatGPT / Codex Cloud Scheduled Tasks** execute on OpenAI's servers (`https://chatgpt.com` → **Scheduled** view), so they fire even when your laptop is closed or powered off.

#### How to Set Up
1. Generate the exact schedule details and prompt:
   ```bash
   python3 <skill_dir>/scripts/install_schedule.py \
     --provider codex \
     --backend codex-cloud \
     --time 05:30 \
     --days 1-5 \
     --timezone America/Sao_Paulo
   ```
2. Open **ChatGPT Web / Codex Cloud** (`https://chatgpt.com` → **Scheduled** or Codex Cloud Automations) and create a recurring scheduled task:
   - **Name**: `Preheat 5h Quota Window`
   - **Cadence**: Weekdays (or your calculated active days) at `<preheat_time>` in your local timezone
   - **Prompt**: `Preheat check-in: reply with OK and take no other actions.`
   - **Environment**: Choose a **Codex Cloud** environment if available so it explicitly targets the Codex quota pool.

> **Important Verification Step (Codex Nuance):** OpenAI has occasionally managed general ChatGPT chat limits and Codex coding limits with separate vs. shared buckets depending on tier. After the first cloud scheduled run fires, check `https://chatgpt.com/codex/settings/usage` once to confirm the **Codex 5-hour countdown** started. If your tier requires a direct Codex CLI/App call to start the Codex timer, use **Option C** on an always-on machine or VPS.

---

### Option B (Local, Always-On Desktop): Native Codex App Automation (`automation.toml`)

Best if your workstation is awake at preheat time with the **Codex Desktop App** running:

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
- Open **Codex App → Automations** (or restart the Codex App) after creating `automation.toml` so the UI syncs **`Preheat 5h Quota Window`**.
- **Requires the computer to be awake and the Codex Desktop App open** — it will skip/pause if the laptop is asleep.

---

### Option C (Always-On Machine / VPS / Server): OS Scheduler via `codex exec`

Best for headless Codex CLI users, home servers, Raspberry Pi / always-on VPS, or plugged-in Macs with a wake schedule (`pmset repeat wakeorpoweron`):

```bash
# Preview first
python3 <skill_dir>/scripts/install_schedule.py \
  --provider codex \
  --backend launchd \
  --time 05:30 \
  --days 1-5 \
  --timezone America/Sao_Paulo \
  --dry-run

# Install (use --backend cron on Linux/VPS, --backend windows-task on Windows)
python3 <skill_dir>/scripts/install_schedule.py \
  --provider codex \
  --backend launchd \
  --time 05:30 \
  --days 1-5 \
  --timezone America/Sao_Paulo
```

- Executes `codex exec --skip-git-repo-check "Reply with OK."` from an empty `~/.preheat/workdir` so it never reads large `AGENTS.md` files or repo trees.
- **Do NOT use GitHub Actions with `OPENAI_API_KEY`**: API-key runs bill per token and do **not** start a ChatGPT subscription's 5-hour rolling window.

---

## 3. Verification & Troubleshooting

1. **Check Codex 5h timer**: Visit `https://chatgpt.com/codex/settings/usage` after a preheat run.
2. **Smoke-test local runner** (Option C):
   ```bash
   ~/.preheat/run-codex.sh && tail -n 5 ~/.preheat/logs/codex.log
   ```
3. **Check status / uninstall**:
   ```bash
   python3 <skill_dir>/scripts/install_schedule.py --status
   python3 <skill_dir>/scripts/install_schedule.py --uninstall --provider codex
   ```
