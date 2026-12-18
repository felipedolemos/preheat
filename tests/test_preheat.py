#!/usr/bin/env python3
"""Unit tests for Preheat scripts (detect_env, analyze_patterns, install_schedule)."""

from __future__ import annotations

import json
import os
import plistlib
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "skills" / "preheat" / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import analyze_patterns as ap  # noqa: E402
import detect_env as de  # noqa: E402
import install_schedule as ins  # noqa: E402


class TestDetectEnv(unittest.TestCase):
    def test_claude_payg_env_flagged_ineligible(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            (home / ".claude").mkdir()
            old_val = os.environ.get("ANTHROPIC_API_KEY")
            os.environ["ANTHROPIC_API_KEY"] = "sk-ant-fake-secret-do-not-leak"
            try:
                report = de.collect_report(home=home, check_cli=False)
                claude = report["providers"]["claude"]
                self.assertEqual(claude["eligibility_hint"], "likely_ineligible_payg")
                self.assertIn("ANTHROPIC_API_KEY", claude["non_eligible_env_vars"])
                # Ensure secret value is NEVER present in serialized output
                self.assertNotIn("sk-ant-fake-secret-do-not-leak", json.dumps(report))
            finally:
                if old_val is None:
                    os.environ.pop("ANTHROPIC_API_KEY", None)
                else:
                    os.environ["ANTHROPIC_API_KEY"] = old_val

    def test_codex_oauth_vs_apikey_no_secret_leak(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            codex_dir = home / ".codex"
            codex_dir.mkdir()
            (codex_dir / "auth.json").write_text(
                json.dumps({"auth_mode": "chatgpt", "tokens": {"access_token": "SECRET_TOKEN_XYZ"}}),
                encoding="utf-8",
            )
            old_codex_home = os.environ.get("CODEX_HOME")
            os.environ["CODEX_HOME"] = str(codex_dir)
            try:
                report = de.collect_report(home=home, check_cli=False)
                codex = report["providers"]["codex"]
                self.assertTrue(codex["detected"])
                self.assertEqual(codex["auth_mode_hint"], "chatgpt")
                self.assertEqual(codex["eligibility_hint"], "likely_eligible_subscription")
                self.assertNotIn("SECRET_TOKEN_XYZ", json.dumps(report))
            finally:
                if old_codex_home is None:
                    os.environ.pop("CODEX_HOME", None)
                else:
                    os.environ["CODEX_HOME"] = old_codex_home


class TestAnalyzePatterns(unittest.TestCase):
    def test_half_window_rule_8am_5h(self) -> None:
        sched = ap.calculate_preheat_schedule(
            start_minutes=8 * 60,
            active_days=[1, 2, 3, 4, 5],
            window_hours=5.0,
            offset_ratio=0.5,
            round_step=5,
            tz_label="America/Sao_Paulo",
        )
        self.assertEqual(sched["workday_start"], "08:00")
        self.assertEqual(sched["preheat_time"], "05:30")
        self.assertEqual(sched["reset_time"], "10:30")
        self.assertEqual(sched["day_shift"], 0)
        self.assertEqual(sched["cron"], "30 5 * * 1-5")
        self.assertEqual(sched["cron_tz"], "CRON_TZ=America/Sao_Paulo 30 5 * * 1-5")
        self.assertEqual(sched["rrule"], "RRULE:FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR;BYHOUR=5;BYMINUTE=30")

    def test_midnight_wraparound_shifts_days_back(self) -> None:
        # Starting at 01:00 Mon-Fri with a 5h window -> preheats at 22:30 Sun-Thu
        sched = ap.calculate_preheat_schedule(
            start_minutes=1 * 60,
            active_days=[1, 2, 3, 4, 5],
            window_hours=5.0,
            offset_ratio=0.5,
            round_step=5,
            tz_label="UTC",
        )
        self.assertEqual(sched["preheat_time"], "22:30")
        self.assertEqual(sched["reset_time"], "03:30")
        self.assertEqual(sched["day_shift"], -1)
        self.assertEqual(sched["preheat_day_numbers"], [0, 1, 2, 3, 4])
        self.assertEqual(sched["cron"], "30 22 * * 0-4")

    def test_late_night_sessions_do_not_skew_morning_start(self) -> None:
        tz, tz_label = ap.get_tz("UTC")
        # 5 weekdays starting at 08:30, plus late-night 01:15 coding sessions
        base = datetime(2026, 12, 7, 0, 0, tzinfo=tz)  # Monday
        timestamps = []
        for i in range(5):
            day = base + timedelta(days=i)
            timestamps.append(day.replace(hour=1, minute=15))  # late night -> should NOT count as 01:15 start
            timestamps.append(day.replace(hour=8, minute=30))  # real morning start
            timestamps.append(day.replace(hour=14, minute=0))
        res = ap.analyze_timestamps(
            timestamps=timestamps,
            excluded_buckets=set(),
            day_start_hour=4,
            strategy="median",
            window_hours=5.0,
            offset_ratio=0.5,
            round_step=5,
            tz_label=tz_label,
            days_lookback=30,
        )
        self.assertTrue(res["sufficient_data"])
        self.assertEqual(res["stats"]["median_start"], "08:30")
        self.assertEqual(res["schedule"]["preheat_time"], "06:00")
        self.assertEqual(res["schedule"]["reset_time"], "11:00")

    def test_preheat_self_runs_are_excluded(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            claude_dir = home / ".claude"
            claude_dir.mkdir()
            preheat_dir = home / ".preheat"
            preheat_dir.mkdir()

            tz, tz_label = ap.get_tz("UTC")
            now = datetime.now(tz).replace(second=0, microsecond=0)
            # Create 4 recent weekdays with an automated 05:30 preheat run + real 08:00 start
            hist_lines = []
            run_lines = []
            d = now - timedelta(days=1)
            added = 0
            while added < 4:
                if d.weekday() < 5:
                    ping = d.replace(hour=5, minute=30)
                    work = d.replace(hour=8, minute=0)
                    hist_lines.append(json.dumps({"timestamp": int(ping.timestamp() * 1000)}))
                    hist_lines.append(json.dumps({"timestamp": int(work.timestamp() * 1000)}))
                    run_lines.append(json.dumps({"timestamp": ping.isoformat(), "provider": "claude"}))
                    added += 1
                d -= timedelta(days=1)

            (claude_dir / "history.jsonl").write_text("\n".join(hist_lines) + "\n", encoding="utf-8")
            (preheat_dir / "runs.jsonl").write_text("\n".join(run_lines) + "\n", encoding="utf-8")

            cutoff = now - timedelta(days=30)
            ts = ap.collect_claude_timestamps(home, tz, cutoff)
            excluded = ap.load_preheat_run_timestamps(home, tz)
            res = ap.analyze_timestamps(
                timestamps=ts,
                excluded_buckets=excluded,
                day_start_hour=4,
                strategy="median",
                window_hours=5.0,
                offset_ratio=0.5,
                round_step=5,
                tz_label=tz_label,
                days_lookback=30,
            )
            # Without exclusion this would have drifted to 05:30 -> 03:00!
            self.assertEqual(res["stats"]["median_start"], "08:00")
            self.assertEqual(res["schedule"]["preheat_time"], "05:30")

    def test_codex_rollout_filename_parsing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            now = datetime.now(timezone.utc)
            d = now - timedelta(days=1)
            sess_dir = home / ".codex" / "sessions" / f"{d.year:04d}" / f"{d.month:02d}" / f"{d.day:02d}"
            sess_dir.mkdir(parents=True)
            fname = f"rollout-{d.strftime('%Y-%m-%d')}T09-00-00-abc123.jsonl"
            (sess_dir / fname).write_text('{"event": "start"}\n', encoding="utf-8")

            old_codex_home = os.environ.get("CODEX_HOME")
            os.environ["CODEX_HOME"] = str(home / ".codex")
            try:
                tz, _ = ap.get_tz("UTC")
                ts = ap.collect_codex_timestamps(home, tz, now - timedelta(days=30))
                self.assertEqual(len(ts), 1)
                self.assertEqual(ts[0].hour, 9)
                self.assertEqual(ts[0].minute, 0)
            finally:
                if old_codex_home is None:
                    os.environ.pop("CODEX_HOME", None)
                else:
                    os.environ["CODEX_HOME"] = old_codex_home


class TestInstallSchedule(unittest.TestCase):
    def test_dry_run_creates_no_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            res = ins.install_schedule(
                provider="antigravity",
                backend="antigravity",
                hour=5,
                minute=30,
                days=[1, 2, 3, 4, 5],
                tz_name="America/Sao_Paulo",
                prompt=ins.DEFAULT_PROMPT,
                model=None,
                home=home,
                dry_run=True,
                skip_system_calls=True,
            )
            self.assertTrue(res["dry_run"])
            self.assertFalse(Path(res["path"]).exists())

    def test_antigravity_sidecar_schema_and_no_user_config_touch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            res = ins.install_schedule(
                provider="antigravity",
                backend="antigravity",
                hour=5,
                minute=30,
                days=[1, 2, 3, 4, 5],
                tz_name="America/Sao_Paulo",
                prompt=ins.DEFAULT_PROMPT,
                model="flash",
                home=home,
                dry_run=False,
                skip_system_calls=True,
            )
            sidecar_file = Path(res["path"])
            self.assertTrue(sidecar_file.is_file())
            data = json.loads(sidecar_file.read_text(encoding="utf-8"))
            self.assertEqual(data["builtin"], "schedule")
            self.assertEqual(data["restart_policy"], "always")
            self.assertEqual(data["args"][0], "CRON_TZ=America/Sao_Paulo 30 5 * * 1-5")
            self.assertEqual(data["args"][1], "--reuse-conversation")
            self.assertEqual(data["args"][2:5], ["agentapi", "new-conversation", "--model=flash"])
            self.assertEqual(data["args"][5], "--")
            # Must NEVER touch user_config.json
            self.assertFalse((home / ".gemini" / "config" / "user_config.json").exists())

    def test_codex_app_automation_toml(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            old_codex_home = os.environ.get("CODEX_HOME")
            os.environ["CODEX_HOME"] = str(home / ".codex")
            try:
                res = ins.install_schedule(
                    provider="codex",
                    backend="codex-app",
                    hour=6,
                    minute=0,
                    days=[0, 1, 2, 3, 4, 5, 6],
                    tz_name="UTC",
                    prompt=ins.DEFAULT_PROMPT,
                    model=None,
                    home=home,
                    dry_run=False,
                    skip_system_calls=True,
                )
                toml_file = Path(res["path"])
                self.assertTrue(toml_file.is_file())
                content = toml_file.read_text(encoding="utf-8")
                self.assertIn("version = 1", content)
                self.assertIn('schedule = "RRULE:FREQ=DAILY;BYHOUR=6;BYMINUTE=0"', content)
            finally:
                if old_codex_home is None:
                    os.environ.pop("CODEX_HOME", None)
                else:
                    os.environ["CODEX_HOME"] = old_codex_home

    def test_launchd_plist_runner_status_and_uninstall(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            res = ins.install_schedule(
                provider="claude",
                backend="launchd",
                hour=5,
                minute=30,
                days=[1, 2, 3, 4, 5],
                tz_name="America/New_York",
                prompt="Reply with OK.",
                model="haiku",
                home=home,
                dry_run=False,
                skip_system_calls=True,
            )
            plist_file = Path(res["plist_path"])
            runner_file = Path(res["runner_path"])
            self.assertTrue(plist_file.is_file())
            self.assertTrue(runner_file.is_file())
            self.assertTrue(os.access(runner_file, os.X_OK))

            runner_text = runner_file.read_text(encoding="utf-8")
            self.assertIn("--model haiku", runner_text)
            self.assertIn("--no-session-persistence", runner_text)
            self.assertIn("--max-turns 1", runner_text)

            with plist_file.open("rb") as fh:
                plist_data = plistlib.load(fh)
            self.assertEqual(plist_data["Label"], "dev.preheat.claude")
            self.assertEqual(len(plist_data["StartCalendarInterval"]), 5)
            self.assertEqual(plist_data["StartCalendarInterval"][0], {"Weekday": 1, "Hour": 5, "Minute": 30})

            # Verify --status sees it
            status = ins.inspect_status(home, skip_system_calls=True)
            self.assertEqual(len(status["local_schedules"]), 1)
            self.assertEqual(status["local_schedules"][0]["backend"], "launchd")

            # Verify --uninstall cleans it up
            uninstalled = ins.uninstall_schedules("claude", home, dry_run=False, skip_system_calls=True)
            self.assertGreaterEqual(len(uninstalled["removed"]), 2)
            self.assertFalse(plist_file.exists())
            self.assertFalse(runner_file.exists())

    def test_crontab_upsert_and_remove_preserves_other_lines(self) -> None:
        existing = "0 2 * * * /usr/local/bin/backup.sh\n30 5 * * 1-5 /old/run.sh # preheat:claude\n"
        updated = ins.upsert_crontab_line(existing, "# preheat:claude", "0 6 * * 1-5 /new/run.sh")
        self.assertIn("/usr/local/bin/backup.sh", updated)
        self.assertNotIn("/old/run.sh", updated)
        self.assertIn("0 6 * * 1-5 /new/run.sh # preheat:claude", updated)

        cleaned, removed = ins.remove_crontab_tag(updated, "# preheat:claude")
        self.assertTrue(removed)
        self.assertEqual(cleaned.strip(), "0 2 * * * /usr/local/bin/backup.sh")

    def test_cli_entrypoints_run_cleanly(self) -> None:
        proc = subprocess.run(
            [
                sys.executable,
                str(SCRIPTS_DIR / "analyze_patterns.py"),
                "--start-time",
                "08:00",
                "--window-hours",
                "5",
                "--timezone",
                "America/Sao_Paulo",
                "--json",
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        data = json.loads(proc.stdout)
        self.assertEqual(data["schedule"]["preheat_time"], "05:30")
        self.assertEqual(data["schedule"]["reset_time"], "10:30")

    def test_windows_task_escapes_inner_quotes(self) -> None:
        out = ins.build_windows_task_instructions("claude", 5, 30, [1, 2, 3, 4, 5], "Reply with OK.")
        self.assertIn('\\"Reply with OK.\\"', out["install_command"])
        self.assertIn("/SC WEEKLY /D MON,TUE,WED,THU,FRI /ST 05:30", out["install_command"])

    def test_cloud_first_backends_all_providers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            report = de.collect_report(home=home, check_cli=False)
            self.assertEqual(report["providers"]["claude"]["recommended_backends"][0], "claude-cloud")
            self.assertEqual(report["providers"]["antigravity"]["recommended_backends"][0], "antigravity-cloud")
            self.assertEqual(report["providers"]["codex"]["recommended_backends"][0], "codex-cloud")

            cc = ins.install_schedule("claude", "claude-cloud", 5, 30, [1, 2, 3, 4, 5], "UTC", ins.DEFAULT_PROMPT, None, home, True)
            self.assertTrue(cc["works_when_laptop_asleep"])
            self.assertFalse(cc["repository_required"])

            ag = ins.install_schedule("antigravity", "antigravity-cloud", 5, 30, [1, 2, 3, 4, 5], "America/Sao_Paulo", ins.DEFAULT_PROMPT, None, home, True)
            self.assertTrue(ag["works_when_laptop_asleep"])
            self.assertEqual(ag["cron_tz"], "CRON_TZ=America/Sao_Paulo 30 5 * * 1-5")

            cx = ins.install_schedule("codex", "codex-cloud", 5, 30, [1, 2, 3, 4, 5], "UTC", ins.DEFAULT_PROMPT, None, home, True)
            self.assertTrue(cx["works_when_laptop_asleep"])
            self.assertIn("BYDAY=MO,TU,WE,TH,FR", cx["rrule"])


if __name__ == "__main__":
    unittest.main()
