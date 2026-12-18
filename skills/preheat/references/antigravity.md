# Antigravity — Preheat Reference

Google Antigravity applies a **5-hour rolling quota window** (alongside weekly resets) specifically to **personal Google Accounts on paid Google AI Pro and Google AI Ultra** plans.

---

## 1. Plan Eligibility

| Account / Plan | 5-Hour Rolling Window? | Preheat Recommended? |
| :--- | :--- | :--- |
| **Personal Google Account — Paid Google AI Pro** | Yes (`5h` + weekly resets) | **Yes** |
| **Personal Google Account — Google AI Ultra** | Yes (`5h` + weekly resets) | **Yes** |
| **Personal Google Account — Free / Google AI Plus** | No (weekly refresh only) | **No — skip** |
| **Google Workspace — Team Standard / Team Premium** | No (per-seat shared Gemini quota; no 5h resets) | **No — skip** |
| **Google Workspace — Pay-As-You-Go (PAYG)** | No (per-token API pricing) | **No — skip** |
| **Google Cloud Project PAYG / Gemini Enterprise** | No | **No — skip** |
| **Personal Gemini API Key (BYOK / `GEMINI_API_KEY`)** | No | **No — skip** |

> **Important Guardrail:** Never apply consumer 5-hour reset rules to Google Workspace Team or PAYG accounts — they do not use 5-hour buckets. Always confirm the user is on a personal **Google AI Pro** or **Google AI Ultra** plan before setting up Antigravity preheating.

---

## 2. Scheduling Options (Best → Fallback)

### Option A (Recommended): Native Antigravity Scheduled Automation (`sidecar.json`)

Antigravity has a built-in background cron scheduler (`"builtin": "schedule"`) managed in the **Automations** dashboard.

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
  "description": "Every workday at 05:30 (America/Sao_Paulo), sends a minimal check-in to warm up the 5-hour quota window so it resets mid-morning."
}
```

Why this configuration is ideal:
- **`CRON_TZ=<IANA>`**: Always fires in the user's exact local timezone (even across DST transitions).
- **`--reuse-conversation`**: Reuses a single conversation instead of creating hundreds of clutter conversations in the sidebar.
- **Zero extra permissions required**: Because the prompt instructs the agent to take no tool actions, no `access_grants` or `workspace_uris` are needed.

#### Step 2: Instruct the User to Enable It in the Dashboard

> **CRITICAL GUARDRAIL:** Never modify `user_config.json` or call any RPC to enable the sidecar yourself!

After writing `sidecar.json`, tell the user:
1. The automation **`Preheat 5h Quota Window`** (`preheat-quota`) has been created.
2. Enable it in the **Automations** dashboard: `[Open Automations Dashboard](sidecar://dashboard)`
3. Note that your computer must be awake and Antigravity running for local scheduled automations to fire.

---

### Option B: Local OS Scheduler via `agy` CLI (Fallback)

If the user runs Antigravity CLI (`agy`) headlessly without the desktop app, you can generate an OS schedule (`--provider antigravity --backend launchd|cron|windows-task`), though **Option A (Native Antigravity Automation)** is strongly preferred for desktop users.

---

## 3. Verification & Cleanup

- **Check runs**: Open **Automations** → **`Preheat 5h Quota Window`** → **Runs**, or inspect `~/.gemini/antigravity/sidecar_data/preheat-quota/logs/`.
- **Check active quota**: Open **Settings → Models & Usage** (App) or run `/usage` in `agy` CLI.
- **Uninstall**:
  1. Disable/delete **`Preheat 5h Quota Window`** in `[Open Automations Dashboard](sidecar://dashboard)`.
  2. Run:
     ```bash
     python3 <skill_dir>/scripts/install_schedule.py --uninstall --provider antigravity
     ```
