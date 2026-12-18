#!/usr/bin/env python3
"""Stage 2: Privacy-first workday start analyzer and half-window preheat calculator.

Reads ONLY activity timestamps (never prompt text or code) from local Claude Code,
Codex, Antigravity, or optional git commit history, determines your typical workday
start time, and calculates the optimal preheat schedule:

    preheat_time = workday_start - (window_hours * offset_ratio)

Default: half-window rule (offset_ratio = 0.5, window_hours = 5.0 -> 2h 30m early).
Example: 08:00 start -> 05:30 preheat -> fresh 5-hour quota reset at 10:30!
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import subprocess
import sys
from collections import defaultdict
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None  # type: ignore[assignment]


# Regexes for fast timestamp extraction without parsing large tool-output payloads
ISO_TS_RE = re.compile(
    r'"(?:timestamp|created_at|createdAt)"\s*:\s*"(\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?)"'
)
NUM_TS_RE = re.compile(r'"(?:timestamp|ts|created_at)"\s*:\s*(\d{10,13})\b')
CODEX_FILENAME_TS_RE = re.compile(r"rollout-(\d{4}-\d{2}-\d{2})T(\d{2})-(\d{2})-(\d{2})")

DAY_NAMES = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]
RRULE_DAYS = ["SU", "MO", "TU", "WE", "TH", "FR", "SA"]


def get_tz(tz_name: str | None) -> tuple[Any, str]:
    """Resolve a tzinfo object and label."""
    if tz_name and ZoneInfo is not None:
        try:
            return ZoneInfo(tz_name), tz_name
        except Exception:
            pass

    # Try local IANA timezone via /etc/localtime symlink
    localtime = Path("/etc/localtime")
    if localtime.exists():
        try:
            resolved = os.path.realpath(str(localtime))
            for marker in ("zoneinfo/posix/", "zoneinfo/right/", "zoneinfo/"):
                if marker in resolved:
                    candidate = resolved.split(marker, 1)[1].strip("/")
                    if candidate and ZoneInfo is not None:
                        try:
                            return ZoneInfo(candidate), candidate
                        except Exception:
                            pass
        except OSError:
            pass

    local_tz = datetime.now().astimezone().tzinfo or timezone.utc
    return local_tz, tz_name or (datetime.now().astimezone().tzname() or "UTC")


def parse_iso_timestamp(raw: str, local_tz: Any) -> datetime | None:
    s = raw.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    # Handle +0000 without colon
    if re.search(r"[+-]\d{4}$", s):
        s = s[:-2] + ":" + s[-2:]
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=local_tz)
    return dt.astimezone(local_tz)


def parse_epoch_timestamp(raw_num: str, local_tz: Any) -> datetime | None:
    try:
        val = int(raw_num)
    except ValueError:
        return None
    # Distinguish milliseconds (13 digits) vs seconds (10 digits)
    if val > 10**11:
        sec = val / 1000.0
    else:
        sec = float(val)
    # Sanity check: between 2020-01-01 and 2100-01-01
    if sec < 1577836800 or sec > 4102444800:
        return None
    try:
        return datetime.fromtimestamp(sec, tz=timezone.utc).astimezone(local_tz)
    except (OverflowError, OSError, ValueError):
        return None


def extract_timestamps_from_jsonl(
    path: Path,
    local_tz: Any,
    cutoff: datetime,
    max_lines: int = 50000,
) -> list[datetime]:
    """Fast regex-based timestamp extraction from JSONL without reading prompt payloads."""
    results: list[datetime] = []
    try:
        with path.open("r", encoding="utf-8", errors="ignore") as fh:
            for idx, line in enumerate(fh):
                if idx >= max_lines:
                    break
                # Avoid scanning multi-megabyte base64/tool lines beyond the first 1024 chars
                head = line[:1024]
                matched = False
                for m in ISO_TS_RE.finditer(head):
                    dt = parse_iso_timestamp(m.group(1), local_tz)
                    if dt and dt >= cutoff:
                        results.append(dt)
                    matched = True
                    break
                if not matched:
                    for m in NUM_TS_RE.finditer(head):
                        dt = parse_epoch_timestamp(m.group(1), local_tz)
                        if dt and dt >= cutoff:
                            results.append(dt)
                        break
    except OSError:
        return results
    return results


def load_preheat_run_timestamps(home: Path, local_tz: Any) -> set[tuple[date, int]]:
    """Load timestamps of past automated preheat pings (rounded to 5-min buckets) to exclude them."""
    runs_file = home / ".preheat" / "runs.jsonl"
    buckets: set[tuple[date, int]] = set()
    if not runs_file.is_file():
        return buckets
    try:
        with runs_file.open("r", encoding="utf-8", errors="ignore") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    item = json.loads(line)
                except json.JSONDecodeError:
                    continue
                ts = item.get("timestamp")
                if isinstance(ts, str):
                    dt = parse_iso_timestamp(ts, local_tz)
                    if dt:
                        minute_bucket = (dt.hour * 60 + dt.minute) // 5
                        buckets.add((dt.date(), minute_bucket))
    except OSError:
        pass
    return buckets


def collect_claude_timestamps(home: Path, local_tz: Any, cutoff: datetime) -> list[datetime]:
    claude_dir = home / ".claude"
    if not claude_dir.is_dir():
        return []

    timestamps: list[datetime] = []
    history_file = claude_dir / "history.jsonl"
    if history_file.is_file():
        timestamps.extend(extract_timestamps_from_jsonl(history_file, local_tz, cutoff))

    projects_dir = claude_dir / "projects"
    if projects_dir.is_dir():
        cutoff_epoch = cutoff.timestamp()
        for jsonl_file in projects_dir.rglob("*.jsonl"):
            try:
                st = jsonl_file.stat()
            except OSError:
                continue
            if st.st_mtime < cutoff_epoch:
                continue
            file_ts = extract_timestamps_from_jsonl(jsonl_file, local_tz, cutoff, max_lines=5000)
            if file_ts:
                timestamps.extend(file_ts)
            else:
                dt = datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).astimezone(local_tz)
                if dt >= cutoff:
                    timestamps.append(dt)
    return timestamps


def collect_codex_timestamps(home: Path, local_tz: Any, cutoff: datetime) -> list[datetime]:
    codex_home = Path(os.environ.get("CODEX_HOME", str(home / ".codex"))).expanduser()
    if not codex_home.is_dir():
        return []

    timestamps: list[datetime] = []
    history_file = codex_home / "history.jsonl"
    if history_file.is_file():
        timestamps.extend(extract_timestamps_from_jsonl(history_file, local_tz, cutoff))

    sessions_dir = codex_home / "sessions"
    if sessions_dir.is_dir():
        cutoff_epoch = cutoff.timestamp()
        for jsonl_file in sessions_dir.rglob("rollout-*.jsonl"):
            try:
                st = jsonl_file.stat()
            except OSError:
                continue
            if st.st_mtime < cutoff_epoch:
                continue
            file_ts = extract_timestamps_from_jsonl(jsonl_file, local_tz, cutoff, max_lines=200)
            if file_ts:
                timestamps.extend(file_ts)
                continue
            m = CODEX_FILENAME_TS_RE.search(jsonl_file.name)
            if m:
                iso_guess = f"{m.group(1)}T{m.group(2)}:{m.group(3)}:{m.group(4)}"
                dt = parse_iso_timestamp(iso_guess, local_tz)
                if dt and dt >= cutoff:
                    timestamps.append(dt)
    return timestamps


def collect_antigravity_timestamps(home: Path, local_tz: Any, cutoff: datetime) -> list[datetime]:
    brain_dir = home / ".gemini" / "antigravity" / "brain"
    if not brain_dir.is_dir():
        return []

    timestamps: list[datetime] = []
    cutoff_epoch = cutoff.timestamp()
    for conv_dir in brain_dir.iterdir():
        if not conv_dir.is_dir():
            continue
        transcript = conv_dir / ".system_generated" / "logs" / "transcript.jsonl"
        if transcript.is_file():
            try:
                if transcript.stat().st_mtime < cutoff_epoch:
                    continue
            except OSError:
                continue
            file_ts = extract_timestamps_from_jsonl(transcript, local_tz, cutoff, max_lines=500)
            if file_ts:
                timestamps.extend(file_ts)
                continue
        try:
            st = conv_dir.stat()
            # Use birthtime on macOS when available, otherwise mtime
            ts_val = getattr(st, "st_birthtime", None) or st.st_mtime
            if ts_val >= cutoff_epoch:
                timestamps.append(datetime.fromtimestamp(ts_val, tz=timezone.utc).astimezone(local_tz))
        except OSError:
            continue
    return timestamps


def collect_git_timestamps(repo_path: Path, local_tz: Any, days: int) -> list[datetime]:
    if not repo_path.is_dir():
        return []
    email = ""
    try:
        res = subprocess.run(
            ["git", "-C", str(repo_path), "config", "user.email"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if res.returncode == 0:
            email = res.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return []

    cmd = ["git", "-C", str(repo_path), "log", f"--since={days} days ago", "--format=%aI"]
    if email:
        cmd.append(f"--author={email}")

    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=10, check=False)
    except (OSError, subprocess.SubprocessError):
        return []
    if proc.returncode != 0:
        return []

    timestamps: list[datetime] = []
    for line in proc.stdout.splitlines():
        dt = parse_iso_timestamp(line, local_tz)
        if dt:
            timestamps.append(dt)
    return timestamps


def minutes_since_day_boundary(dt: datetime, day_start_hour: int) -> tuple[date, int]:
    """Map timestamp to (workday_date, minutes_from_midnight_of_workday).

    Activity between 00:00 and (day_start_hour - 1):59 is attributed to the previous
    calendar workday as late-night activity (>= 24*60 minutes), so a 1:30 AM late
    coding session is NOT miscounted as starting work at 1:30 AM!
    """
    total_min = dt.hour * 60 + dt.minute
    boundary_min = day_start_hour * 60
    if total_min < boundary_min:
        return dt.date() - timedelta(days=1), total_min + 24 * 60
    return dt.date(), total_min


def percentile(sorted_vals: list[int], p: float) -> int:
    if not sorted_vals:
        raise ValueError("Empty list")
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    k = (len(sorted_vals) - 1) * p
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return sorted_vals[int(k)]
    return int(round(sorted_vals[f] + (sorted_vals[c] - sorted_vals[f]) * (k - f)))


def round_minutes(total_minutes: int, step: int) -> int:
    if step <= 1:
        return total_minutes % (24 * 60)
    return (int(round(total_minutes / step)) * step) % (24 * 60)


def fmt_hhmm(minutes_of_day: int) -> str:
    m = minutes_of_day % (24 * 60)
    return f"{m // 60:02d}:{m % 60:02d}"


def parse_hhmm(text: str) -> int:
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", text.strip())
    if not m:
        raise ValueError(f"Invalid HH:MM time: {text!r}")
    hh, mm = int(m.group(1)), int(m.group(2))
    if not (0 <= hh <= 23 and 0 <= mm <= 59):
        raise ValueError(f"Time out of range: {text!r}")
    return hh * 60 + mm


def parse_cron_days(spec: str) -> list[int]:
    """Parse cron day-of-week spec (0=Sun..6=Sat, 7=Sun) into sorted unique ints."""
    spec = spec.strip().lower()
    if spec in {"*", "0-6", "daily", "everyday"}:
        return [0, 1, 2, 3, 4, 5, 6]
    if spec in {"weekdays", "mon-fri", "1-5"}:
        return [1, 2, 3, 4, 5]

    name_map = {
        "sun": 0, "mon": 1, "tue": 2, "wed": 3, "thu": 4, "fri": 5, "sat": 6,
    }
    days: set[int] = set()
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            start_s, end_s = part.split("-", 1)
            s = name_map.get(start_s[:3], int(start_s) % 7)
            e = name_map.get(end_s[:3], int(end_s) % 7)
            if s <= e:
                days.update(range(s, e + 1))
            else:
                days.update(range(s, 7))
                days.update(range(0, e + 1))
        else:
            d = name_map.get(part[:3], int(part) % 7)
            days.add(d)
    return sorted(days)


def format_cron_days(days: list[int]) -> str:
    days = sorted(set(d % 7 for d in days))
    if days == [0, 1, 2, 3, 4, 5, 6]:
        return "*"
    if days == [1, 2, 3, 4, 5]:
        return "1-5"
    # Collapse contiguous ranges nicely
    ranges: list[str] = []
    start = prev = days[0]
    for d in days[1:]:
        if d == prev + 1:
            prev = d
        else:
            ranges.append(f"{start}" if start == prev else f"{start}-{prev}")
            start = prev = d
    ranges.append(f"{start}" if start == prev else f"{start}-{prev}")
    return ",".join(ranges)


def shift_days(days: list[int], delta: int) -> list[int]:
    return sorted({(d + delta) % 7 for d in days})


def build_rrule(days: list[int], hour: int, minute: int) -> str:
    days = sorted(set(d % 7 for d in days))
    if days == [0, 1, 2, 3, 4, 5, 6]:
        return f"RRULE:FREQ=DAILY;BYHOUR={hour};BYMINUTE={minute}"
    byday = ",".join(RRULE_DAYS[d] for d in days)
    return f"RRULE:FREQ=WEEKLY;BYDAY={byday};BYHOUR={hour};BYMINUTE={minute}"


def calculate_preheat_schedule(
    start_minutes: int,
    active_days: list[int],
    window_hours: float,
    offset_ratio: float,
    round_step: int,
    tz_label: str,
) -> dict[str, Any]:
    """Compute preheat time, predicted reset time, cron, CRON_TZ, and RRULE."""
    window_minutes = int(round(window_hours * 60))
    offset_minutes = int(round(window_minutes * offset_ratio))

    raw_preheat = start_minutes - offset_minutes
    day_shift = 0
    while raw_preheat < 0:
        raw_preheat += 24 * 60
        day_shift -= 1

    # Round preheat time cleanly
    preheat_min = round_minutes(raw_preheat, round_step)
    # Handle rounding wrap at 23:58 -> 00:00
    if raw_preheat >= 24 * 60 - round_step and preheat_min < round_step:
        day_shift += 1

    reset_min = (preheat_min + window_minutes) % (24 * 60)
    preheat_days = shift_days(active_days, day_shift) if day_shift != 0 else sorted(set(active_days))

    ph_hour, ph_minute = divmod(preheat_min, 60)
    cron_days = format_cron_days(preheat_days)
    cron_expr = f"{ph_minute} {ph_hour} * * {cron_days}"
    cron_tz_expr = f"CRON_TZ={tz_label} {cron_expr}"
    rrule = build_rrule(preheat_days, ph_hour, ph_minute)

    return {
        "workday_start": fmt_hhmm(start_minutes),
        "window_hours": window_hours,
        "offset_ratio": offset_ratio,
        "offset_minutes": offset_minutes,
        "preheat_time": fmt_hhmm(preheat_min),
        "reset_time": fmt_hhmm(reset_min),
        "day_shift": day_shift,
        "workdays": [DAY_NAMES[d] for d in sorted(set(active_days))],
        "preheat_days": [DAY_NAMES[d] for d in preheat_days],
        "preheat_day_numbers": preheat_days,
        "cron": cron_expr,
        "cron_tz": cron_tz_expr,
        "rrule": rrule,
        "timezone": tz_label,
    }


def build_ascii_timeline(schedule: dict[str, Any]) -> str:
    start = schedule["workday_start"]
    preheat = schedule["preheat_time"]
    reset = schedule["reset_time"]
    win = schedule["window_hours"]
    win_str = f"{win:g}h"
    off_h = schedule["offset_minutes"] / 60.0
    off_str = f"{off_h:g}h"

    cold_reset_min = (parse_hhmm(start) + int(round(win * 60))) % (24 * 60)
    cold_reset = fmt_hhmm(cold_reset_min)

    return "\n".join([
        f"WITHOUT PREHEAT (cold start at {start}, {win_str} window):",
        f"  {start} ███████████ {reset} [HIT LIMIT -> waiting until {cold_reset}] ░░░░░░ {cold_reset} ████",
        "",
        f"WITH PREHEAT (1 lightweight ping at {preheat} = {off_str} before {start}):",
        f"  {preheat} ▓────────── {start} ███████████ {reset} [FRESH 100% RESET!] ████████████",
    ])


def build_histogram(day_starts: dict[date, int]) -> list[dict[str, Any]]:
    counts: dict[int, int] = defaultdict(int)
    for mins in day_starts.values():
        hour = (mins // 60) % 24
        counts[hour] += 1
    if not counts:
        return []
    out: list[dict[str, Any]] = []
    for hour in range(min(counts), max(counts) + 1):
        c = counts.get(hour, 0)
        if c > 0:
            out.append({"hour": f"{hour:02d}:00", "days": c, "bar": "#" * min(c, 30)})
    return out


def analyze_timestamps(
    timestamps: list[datetime],
    excluded_buckets: set[tuple[date, int]],
    day_start_hour: int,
    strategy: str,
    window_hours: float,
    offset_ratio: float,
    round_step: int,
    tz_label: str,
    days_lookback: int,
) -> dict[str, Any]:
    # Group earliest activity per local workday, ignoring automated preheat pings
    workday_first: dict[date, int] = {}
    for dt in timestamps:
        bucket = (dt.date(), (dt.hour * 60 + dt.minute) // 5)
        if bucket in excluded_buckets:
            continue
        wdate, wmin = minutes_since_day_boundary(dt, day_start_hour)
        # Only count real daytime starts (< 24*60) when determining workday start
        if wmin >= 24 * 60:
            continue
        if wdate not in workday_first or wmin < workday_first[wdate]:
            workday_first[wdate] = wmin

    if not workday_first:
        return {
            "sufficient_data": False,
            "sample_days": 0,
            "reason": "No local activity timestamps found in the lookback window.",
            "timezone": tz_label,
        }

    # Count activity by day of week (cron convention: 0=Sun..6=Sat)
    dow_counts: dict[int, int] = defaultdict(int)
    weekday_starts: list[int] = []
    weekend_starts: list[int] = []

    for wdate, wmin in workday_first.items():
        cron_dow = (wdate.weekday() + 1) % 7  # Python Mon=0..Sun=6 -> Cron Sun=0..Sat=6
        dow_counts[cron_dow] += 1
        if cron_dow in (1, 2, 3, 4, 5):
            weekday_starts.append(wmin)
        else:
            weekend_starts.append(wmin)

    all_starts = sorted(workday_first.values())
    weekday_sorted = sorted(weekday_starts)
    target_pool = weekday_sorted if len(weekday_sorted) >= 3 else all_starts

    median_min = percentile(target_pool, 0.50)
    p25_min = percentile(target_pool, 0.25)
    earliest_min = target_pool[0]
    latest_min = target_pool[-1]

    chosen_start = p25_min if strategy == "p25" else median_min

    # Decide active days: default Mon-Fri; include Sat/Sun if active >= 30% of observed weeks
    weeks_observed = max(1.0, days_lookback / 7.0)
    active_days = [1, 2, 3, 4, 5]
    if dow_counts.get(6, 0) / weeks_observed >= 0.30:
        active_days.append(6)
    if dow_counts.get(0, 0) / weeks_observed >= 0.30:
        active_days.insert(0, 0)
    # If the user mostly works weekends (e.g., side projects only)
    if len(weekday_starts) < 2 and len(weekend_starts) >= 2:
        active_days = sorted(d for d, cnt in dow_counts.items() if cnt >= 1)

    schedule = calculate_preheat_schedule(
        start_minutes=chosen_start,
        active_days=active_days,
        window_hours=window_hours,
        offset_ratio=offset_ratio,
        round_step=round_step,
        tz_label=tz_label,
    )

    return {
        "sufficient_data": len(workday_first) >= 3,
        "sample_days": len(workday_first),
        "weekday_days": len(weekday_starts),
        "weekend_days": len(weekend_starts),
        "strategy": strategy,
        "day_start_hour": day_start_hour,
        "stats": {
            "median_start": fmt_hhmm(median_min),
            "p25_start": fmt_hhmm(p25_min),
            "earliest_start": fmt_hhmm(earliest_min),
            "latest_start": fmt_hhmm(latest_min),
            "by_day_of_week": {DAY_NAMES[d]: dow_counts.get(d, 0) for d in range(7)},
        },
        "histogram": build_histogram(workday_first),
        "schedule": schedule,
        "timeline": build_ascii_timeline(schedule),
        "timezone": tz_label,
    }


def format_human(result: dict[str, Any]) -> str:
    lines = ["Preheat — Workday Pattern Analysis", "=================================="]
    if result.get("mode") == "manual":
        lines.append("Mode: Manual start time override")
    else:
        lines.append(f"Sample days analyzed: {result.get('sample_days', 0)} (timezone: {result['timezone']})")
        if not result.get("sufficient_data"):
            lines.append("Warning: Fewer than 3 active days found; confirm or provide a manual --start-time.")

    stats = result.get("stats")
    if stats:
        lines.extend([
            f"Median start:   {stats['median_start']}   (Early 25th pct: {stats['p25_start']})",
            f"Range:          {stats['earliest_start']} – {stats['latest_start']}",
        ])

    hist = result.get("histogram") or []
    if hist:
        lines.append("")
        lines.append("Start-time distribution:")
        for row in hist:
            lines.append(f"  {row['hour']} | {row['bar']} ({row['days']}d)")

    sched = result.get("schedule")
    if sched:
        lines.extend([
            "",
            "Recommended Preheat Schedule:",
            f"  Workday start:   {sched['workday_start']} ({', '.join(sched['workdays'])})",
            f"  Rolling window:  {sched['window_hours']:g}h (preheat offset: {sched['offset_minutes']}m)",
            f"  Preheat time:    {sched['preheat_time']} ({', '.join(sched['preheat_days'])}) {sched['timezone']}",
            f"  Predicted reset: {sched['reset_time']} {sched['timezone']}",
            f"  Cron:            {sched['cron']}",
            f"  Antigravity:     {sched['cron_tz']}",
            f"  Codex RRULE:     {sched['rrule']}",
            "",
            result.get("timeline", ""),
        ])
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Analyze local AI agent session timestamps and calculate optimal preheat timing."
    )
    parser.add_argument(
        "--provider",
        choices=["claude", "codex", "antigravity", "all"],
        default="all",
        help="Which platform history to scan (default: all)",
    )
    parser.add_argument("--days", type=int, default=30, help="Lookback window in days (default: 30)")
    parser.add_argument(
        "--day-start-hour",
        type=int,
        default=4,
        help="Hour boundary separating late-night sessions from morning starts (default: 4)",
    )
    parser.add_argument(
        "--window-hours",
        type=float,
        default=5.0,
        help="Rolling quota window length in hours (default: 5.0)",
    )
    parser.add_argument(
        "--offset-ratio",
        type=float,
        default=0.5,
        help="Fraction of rolling window to preheat before workday start (default: 0.5)",
    )
    parser.add_argument(
        "--strategy",
        choices=["median", "p25"],
        default="median",
        help="Use median (balanced) or p25 (earlier coverage) workday start (default: median)",
    )
    parser.add_argument(
        "--round-minutes",
        type=int,
        default=5,
        help="Round preheat time to nearest N minutes (default: 5; use 1 for exact)",
    )
    parser.add_argument("--start-time", type=str, default=None, help="Manual workday start HH:MM (skips log scan)")
    parser.add_argument(
        "--days-of-week",
        type=str,
        default="1-5",
        help="Days of week for manual --start-time (e.g. '1-5' or '0-6', default: 1-5)",
    )
    parser.add_argument("--timezone", type=str, default=None, help="Override IANA timezone (e.g. America/Sao_Paulo)")
    parser.add_argument("--include-git", action="store_true", help="Also scan git commit timestamps in --git-repo")
    parser.add_argument("--git-repo", type=Path, default=Path.cwd(), help="Git repository path for --include-git")
    parser.add_argument("--home", type=Path, default=None, help="Override home directory (for testing)")
    parser.add_argument("--json", action="store_true", help="Output machine-readable JSON")
    args = parser.parse_args()

    local_tz, tz_label = get_tz(args.timezone)

    if args.start_time:
        start_min = parse_hhmm(args.start_time)
        active_days = parse_cron_days(args.days_of_week)
        schedule = calculate_preheat_schedule(
            start_minutes=start_min,
            active_days=active_days,
            window_hours=args.window_hours,
            offset_ratio=args.offset_ratio,
            round_step=args.round_minutes,
            tz_label=tz_label,
        )
        result: dict[str, Any] = {
            "mode": "manual",
            "sufficient_data": True,
            "sample_days": 0,
            "schedule": schedule,
            "timeline": build_ascii_timeline(schedule),
            "timezone": tz_label,
        }
    else:
        resolved_home = (args.home or Path.home()).expanduser()
        now = datetime.now(local_tz)
        cutoff = now - timedelta(days=args.days)

        sources: dict[str, int] = {}
        timestamps: list[datetime] = []

        if args.provider in ("claude", "all"):
            ts = collect_claude_timestamps(resolved_home, local_tz, cutoff)
            sources["claude"] = len(ts)
            timestamps.extend(ts)
        if args.provider in ("codex", "all"):
            ts = collect_codex_timestamps(resolved_home, local_tz, cutoff)
            sources["codex"] = len(ts)
            timestamps.extend(ts)
        if args.provider in ("antigravity", "all"):
            ts = collect_antigravity_timestamps(resolved_home, local_tz, cutoff)
            sources["antigravity"] = len(ts)
            timestamps.extend(ts)
        if args.include_git:
            ts = collect_git_timestamps(args.git_repo, local_tz, args.days)
            sources["git"] = len(ts)
            timestamps.extend(ts)

        excluded = load_preheat_run_timestamps(resolved_home, local_tz)
        result = analyze_timestamps(
            timestamps=timestamps,
            excluded_buckets=excluded,
            day_start_hour=args.day_start_hour,
            strategy=args.strategy,
            window_hours=args.window_hours,
            offset_ratio=args.offset_ratio,
            round_step=args.round_minutes,
            tz_label=tz_label,
            days_lookback=args.days,
        )
        result["mode"] = "auto"
        result["provider"] = args.provider
        result["sources"] = sources

    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print(format_human(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
