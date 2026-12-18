# Antigravity — Preheat Reference

Google Antigravity applies a **5-hour rolling quota window** (alongside weekly resets) specifically to **personal Google Accounts on paid Google AI Pro and Google AI Ultra** plans.

---

## 1. Plan Eligibility

| Account / Plan | 5-Hour Rolling Window? | Cloud Remote Agents Included? | Preheat Recommended? |
| :--- | :--- | :--- | :--- |
| **Personal Google Account — Paid Google AI Pro** | Yes (`5h` + weekly resets) | **Yes** | **Yes** |
| **Personal Google Account — Google AI Ultra** | Yes (`5h` + weekly resets) | **Yes** | **Yes** |
| **Personal Google Account — Free / Google AI Plus** | No (weekly refresh only) | No | **No — skip** |
| **Google Workspace — Team Standard / Team Premium** | No (per-seat shared Gemini quota; no 5h resets) | Optional (admin) | **No — skip** |
| **Google Workspace — Pay-As-You-Go (PAYG)** | No (per-token API pricing) | Optional (admin) | **No — skip** |
| **Google Cloud Project PAYG / Gemini Enterprise** | No | Varies | **No — skip** |
| **Personal Gemini API Key (BYOK / `GEMINI_API_KEY`)** | No | No | **No — skip** |

> **Important Guardrail:** Never apply consumer 5-hour reset rules to Google Workspace Team or PAYG accounts — they do not use 5-hour buckets. Always confirm the user is on a personal **Google AI Pro** or **Google AI Ultra** plan before setting up Antigravity preheating.

---

## 2. Scheduling Options (Cloud-First → Local Fallback)

### Option A (Recommended — Cloud, Sleep-Proof): Antigravity Cloud Automation (Hosted Remote Agents)

**Why this is #1 for laptop users:**
- **Hosted Remote Agents** are included on **personal Google AI Pro and Google AI Ultra** — the exact same plans that have 5-hour rolling windows.
- **Cloud Automations** created on **Antigravity Web (`antigravity.google`)** execute inside Google's managed cloud environment, so they fire reliably at 5:30 AM **even when your laptop is closed, asleep, or powered off**.

#### How to Set Up
1. Generate the exact schedule payload and prompt:
   ```bash
   python3 <skill_dir>/scripts/install_schedule.py \
     --provider antigravity \
     --backend antigravity-cloud \
     --time 05:30 \
     --days 1-5 \
     --timezone America/Sao_Paulo
   ```
2. Open **Antigravity Web** (`https://antigravity.google`) → **Automations** (or run `/automation` in a Web/Remote Agent session).
3. Create a Cloud Automation with:
   - **Name**: `Preheat 5h Quota Window`
   - **Schedule**: `CRON_TZ=<IANA_TZ> <minute> <hour> * * <days>` (e.g., `CRON_TZ=America/Sao_Paulo 30 5 * * 1-5`)
   - **Prompt**: `Preheat check-in: reply with OK and take no other actions.`
   - **Execution environment**: **Cloud / Hosted Remote Agent** (so it does not depend on your laptop being awake).

---

### Option B (Local, Always-On Machine): Native Local Scheduled Automation (`sidecar.json`)

Best if your workstation stays awake at preheat time (e.g., Mac Mini, desktop PC, or always-on workstation running the Antigravity Desktop App).

> **Laptop Sleep Warning:** Local `sidecar.json` automations run on your local machine and require the computer to be awake and Antigravity running at fire time. Use **Option A (Cloud Automation)** if your laptop sleeps overnight.

#### Step 1: Preview & Create `sidecar.json`
```bash
# Preview first
python3 <skill_dir>/scripts/install_schedule.py \
  --provider antigravity \
  --backend antigravity \
  --time 05:30 \
  --days 1-5 \
  --timezone America/Sao_Paulo \
  --dry-run

# Create ~/.gemini/config/sidecars/preheat-quota/sidecar.json
python3 <skill_dir>/scripts/install_schedule.py \
  --provider antigravity \
  --backend antigravity \
  --time 05:30 \
  --days 1-5 \
  --timezone America/Sao_Paulo
```

*(Optionally pass `--model flash` or another valid model alias if the user wants to pin the preheat run to a specific model.)*

#### Generated `sidecar.json`
Path: `~/.gemini/config/sidecars/preheat-quota/sidecar.json`

```json
{
  "builtin": "schedule",
  "args": [
    "CRON_TZ=America/Sao_Paulo 30 5 * * 1-5",
    "--reuse-conversation",
    "agentapi",
    "new-conversation",
    "--",
    "Preheat check-in: reply with OK and take no other actions."
  ],
  "restart_policy": "always",
  "display_name": "Preheat 5h Quota Window",
  "description": "On cron days 1-5 at 05:30 (America/Sao_Paulo), sends a minimal check-in to preheat your 5-hour quota window so it resets mid-morning."
}
```

#### Step 2: Instruct the User to Enable It in the Dashboard

> **CRITICAL GUARDRAIL:** Never modify `user_config.json` or call any RPC to enable the sidecar yourself!

After writing `sidecar.json`, tell the user:
1. The automation **`Preheat 5h Quota Window`** (`preheat-quota`) has been created.
2. Enable it in the **Automations** dashboard: `[Open Automations Dashboard](sidecar://dashboard)`
3. Remind them that local automations require the machine to be awake and Antigravity running at fire time.

---

### Option C (Fallback): Local OS Scheduler via `agy` CLI

If the user runs Antigravity CLI (`agy`) on an always-on server/desktop without the desktop app, generate an OS schedule (`--provider antigravity --backend launchd|cron|windows-task`).

---

## 3. Verification & Cleanup

- **Check cloud runs**: Open **Antigravity Web** → **Automations** → **`Preheat 5h Quota Window`**.
- **Check local runs**: Open **Automations** → **`Preheat 5h Quota Window`** → **Runs**, or inspect `~/.gemini/antigravity/sidecar_data/preheat-quota/logs/`.
- **Check active quota**: Open **Settings → Models & Usage** (App) or run `/usage` in `agy` CLI.
- **Uninstall**:
  - For Cloud Automation: delete/disable **`Preheat 5h Quota Window`** in Antigravity Web Automations.
  - For Local Automation: disable it in `[Open Automations Dashboard](sidecar://dashboard)` and run:
    ```bash
    python3 <skill_dir>/scripts/install_schedule.py --uninstall --provider antigravity
    ```
