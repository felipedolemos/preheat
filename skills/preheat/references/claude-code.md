# Claude Code — Preheat Reference

Claude Code is the primary platform for **Preheat**. Consumer and seat-based Claude subscriptions share a single **5-hour rolling quota window** across Claude Code (CLI, IDE, Desktop, Cloud) and claude.ai web chats.

---

## 1. Plan Eligibility

| Plan / Auth Mode | 5-Hour Rolling Window? | Preheat Recommended? |
| :--- | :--- | :--- |
| **Claude Pro** | Yes (`5h` rolling + weekly cap) | **Yes** |
| **Claude Max** (5x / 20x) | Yes (`5h` rolling + weekly cap) | **Yes** |
| **Claude Team / Enterprise** (standard subscription seat) | Yes (subject to plan's rolling session limits) | **Yes** |
| **Anthropic API** (`ANTHROPIC_API_KEY`, pay-as-you-go) | No (per-token billing + RPM/TPM limits) | **No — skip** |
| **AWS Bedrock** (`CLAUDE_CODE_USE_BEDROCK=1`) | No | **No — skip** |
| **Google Vertex AI** (`CLAUDE_CODE_USE_VERTEX=1`) | No | **No — skip** |
| **Microsoft Foundry** (`CLAUDE_CODE_USE_FOUNDRY=1`) | No | **No — skip** |

### How to Check Inside Claude Code
- Run `/usage` inside Claude Code to inspect your active `5-hour` and `7-day` limit bars.
- Run `claude auth status` in a terminal to see whether you are authenticated via Claude.ai OAuth or an API key.
- Notice if the user's status line (`~/.claude/statusline.sh`) exposes `rate_limits.five_hour`.

> **Weekly Cap Note:** Anthropic enforces both a 5-hour rolling window and an overarching 7-day cap. Keep the preheat prompt ultra-minimal (`"Reply with OK."`) on a lightweight model (e.g., Haiku) from an empty directory so the preheat consumes negligible weekly quota.

---

## 2. Scheduling Options (Best → Fallback)

### Option A (Recommended — Cloud, Sleep-Proof): Native Cloud Scheduled Task (`RemoteTrigger` / `/schedule`)

**Why this is the gold standard for Claude Code:**
- Runs on **Anthropic's cloud infrastructure** (`claude.ai/code/scheduled`).
- Fires reliably at 5:30 AM **even when your laptop lid is closed or completely powered off**.
- Available on **Pro, Max, Team, and Enterprise** plans (the exact plans with rolling 5-hour windows).
- Draws directly from your **shared 5-hour rolling quota pool** — starting your rolling timer automatically!
- **No GitHub repository required**: Repository attachment is optional for cloud scheduled tasks, so a minimal warm-up prompt doesn't need to clone or scan any repo.

#### If `RemoteTrigger` Tool Is Available in Your Session
Create the scheduled task directly (after user confirmation):
- **Name**: `Preheat 5h Quota Window`
- **Schedule / Cron**: Use the calculated 5-field cron expression in the user's timezone (for example, `30 5 * * 1-5` for 5:30 AM Mon–Fri).
  - Note: Cloud scheduled tasks enforce a minimum 1-hour interval between runs and an account-wide ceiling (e.g., 100 scheduled runs/hour); once a day is well within limits.
- **Model**: Prefer the lightest available model (e.g., Haiku) if selectable.
- **Prompt**:
  ```text
  Preheat check-in: reply with "OK" and take no other actions or tool calls.
  ```
- **Repository**: Leave unattached (optional) so it doesn't waste tokens cloning or scanning files.

#### If Creating via CLI Slash Command (`/schedule`)
Give the user the exact ready-to-run command:
```text
/schedule "Preheat check-in: reply with OK and take no other actions." --cron "30 5 * * 1-5"
```
*(Or open `https://claude.ai/code/scheduled` to create, inspect, pause, or delete the scheduled task visually.)*

---

### Option B: Native Claude Desktop Local Scheduled Task

For users who keep **Claude Desktop** open on an always-on workstation (e.g., Mac Mini / desktop PC):
1. Open **Claude Desktop** → **Scheduled Tasks** (or **Code → Scheduled**).
2. Click **New Scheduled Task**.
3. Set:
   - **Name**: `Preheat 5h Quota Window`
   - **Schedule**: Daily or Weekdays at the calculated preheat time (e.g., `5:30 AM` local time)
   - **Working Folder**: `~/.preheat/workdir` (empty folder so zero project files are loaded)
   - **Prompt**: `Preheat check-in: reply with OK and take no other actions.`
4. Note: Your computer must be awake and Claude Desktop open for it to fire on time (if asleep, Claude Desktop triggers a single catch-up run on wake).

---

### Option C: Local OS Scheduler (`launchd` / `cron` / Task Scheduler) via `claude -p`

Best for headless CLI power users, servers, or users who prefer local control without cloud routines.

Run the bundled installer script:

```bash
# Preview first
python3 <skill_dir>/scripts/install_schedule.py \
  --provider claude \
  --backend launchd \
  --time 05:30 \
  --days 1-5 \
  --timezone America/Sao_Paulo \
  --dry-run

# Apply (use --backend cron on Linux, --backend windows-task on Windows)
python3 <skill_dir>/scripts/install_schedule.py \
  --provider claude \
  --backend launchd \
  --time 05:30 \
  --days 1-5 \
  --timezone America/Sao_Paulo
```

#### What the Installer Generates
1. **Empty working directory**: `~/.preheat/workdir` — ensures `claude -p` does not load any repo's `CLAUDE.md`, git tree, or MCP project configs.
2. **Self-contained runner script**: `~/.preheat/run-claude.sh`:
   - Resolves the absolute path to `claude` (works even under `launchd`/`cron`'s stripped `PATH`).
   - Runs:
     ```bash
     cd "$HOME/.preheat/workdir"
     "$CLAUDE_BIN" -p "Reply with OK." \
       --model haiku \
       --max-turns 1 \
       --no-session-persistence
     ```
   - Logs timestamp, duration, and exit status to `~/.preheat/logs/claude.log` and `~/.preheat/runs.jsonl`.
   - Never prints or stores credentials.
3. **OS Schedule**:
   - **macOS (`launchd`)**: `~/Library/LaunchAgents/dev.preheat.claude.plist` using `StartCalendarInterval` (runs missed job on wake if the Mac was asleep; optionally combine with `sudo pmset repeat wakeorpoweron MTWRF 05:28:00` if on a plugged-in Mac).
   - **Linux (`cron`)**: Managed crontab entry tagged with `# preheat:claude`.
   - **Windows**: PowerShell / `schtasks` command for Windows Task Scheduler.

---

## 3. What NOT to Use for Overnight Preheating

- **Do NOT use `/loop` or `CronCreate`** for morning preheating.
  - Those are **session-scoped**: they stop as soon as your terminal closes and automatically expire after 3 days.
- **Do NOT use GitHub Actions with `ANTHROPIC_API_KEY`** as a cloud workaround.
  - API keys bill per token on Console/API billing and do **not** trigger your Claude Pro/Max 5-hour rolling subscription window.
  - And never extract/paste personal OAuth tokens into third-party CI runners — use Anthropic's built-in **Cloud Scheduled Tasks (`RemoteTrigger` / `/schedule`)** instead!

---

## 4. Verification & Troubleshooting

1. **Test the local runner manually** (if using Option C):
   ```bash
   ~/.preheat/run-claude.sh && tail -n 5 ~/.preheat/logs/claude.log
   ```
2. **Check active schedules**:
   ```bash
   python3 <skill_dir>/scripts/install_schedule.py --status
   ```
3. **Check your active 5-hour window in Claude Code**:
   Run `/usage` after a preheat run — you should see the 5-hour reset countdown already ticking toward your predicted mid-morning reset time!
4. **If `claude -p` says not authenticated under cron/launchd**:
   Run `claude auth status` in your normal shell and verify macOS Keychain access isn't locked while the screen is asleep (if Keychain is locked while asleep, **Option A: Cloud Scheduled Tasks** avoids this completely!).
