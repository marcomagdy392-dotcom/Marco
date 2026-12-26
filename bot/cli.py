"""Command-line interface for Marco's Instagram bot."""

from __future__ import annotations

import argparse
import logging
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from bot.config import load_config
from bot.runner import SessionRunner
from bot.state import BotState


def _configure_logging(verbose: bool) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )


def _cmd_run(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    runner = SessionRunner(config)
    report, rendered = runner.run(
        dry_run=args.dry_run,
        skip_follows=args.skip_follows,
        skip_search=args.skip_search,
        skip_not_interested=args.skip_not_interested,
    )
    if rendered:
        print(rendered)
    else:
        print("Session finished cleanly — nothing new saved/followed and no issues to report.")

    if report.signed_out or report.warning_message:
        return 2
    return 0


def _cmd_status(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    state = BotState.load(config.state_path)
    print(f"Account:        @{state.account}")
    print(f"Paused:         {'YES — ' + state.paused_reason if state.paused_reason else 'No'}")
    print(f"Followed:       {len(state.followed)}")
    print(f"Follow queue:   {len(state.follow_queue)}")
    if state.follow_queue:
        preview = ", ".join(f"@{i.username}" for i in state.follow_queue[:10])
        more = f" (+{len(state.follow_queue) - 10} more)" if len(state.follow_queue) > 10 else ""
        print(f"  Next up:      {preview}{more}")
    print(f"Saved posts:    {len(state.saved_posts)}")
    print(f"Sessions logged:{len(state.sessions)}")
    print(
        f"Schedule:       {config.schedule.run_time} {config.schedule.timezone} "
        f"(days: {config.schedule.days_of_week})"
    )
    return 0


def _cmd_resume(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    state = BotState.load(config.state_path)
    if not state.paused_reason:
        print("Bot is not paused.")
        return 0
    old_reason = state.paused_reason
    state.clear_paused()
    state.save(config.state_path)
    print(f"Cleared pause state (was: {old_reason}). Ready for next session.")
    return 0


def _cmd_add_follow(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    state = BotState.load(config.state_path)
    added = []
    skipped = []
    for raw_user in args.usernames:
        if state.enqueue_follow(raw_user, source="manual_cli", note=args.note):
            added.append(raw_user)
        else:
            skipped.append(raw_user)
    if added:
        state.save(config.state_path)
    if added:
        print("Added to follow queue:", ", ".join(added))
    if skipped:
        print("Skipped (already followed, queued, or ignored):", ", ".join(skipped))
    return 0


def _next_scheduled_run(now: datetime, run_time: str, days_of_week: list[int]) -> datetime:
    hour, minute = (int(x) for x in run_time.split(":", 1))
    candidate = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if candidate <= now:
        candidate += timedelta(days=1)
    for _ in range(8):
        if candidate.weekday() in days_of_week:
            return candidate
        candidate += timedelta(days=1)
    return candidate


def _cmd_schedule(args: argparse.Namespace) -> int:
    """Keep running in the foreground and execute one session daily at the configured time."""
    config = load_config(args.config)
    tz = ZoneInfo(config.schedule.timezone)
    print(
        f"Scheduler started for @{config.account.username} — "
        f"daily at {config.schedule.run_time} ({config.schedule.timezone}), "
        f"days={config.schedule.days_of_week}. Press Ctrl+C to stop."
    )
    try:
        while True:
            now = datetime.now(tz)
            nxt = _next_scheduled_run(
                now, config.schedule.run_time, config.schedule.days_of_week
            )
            wait_sec = max(1.0, (nxt - now).total_seconds())
            print(f"Next run scheduled for {nxt.strftime('%Y-%m-%d %H:%M %Z')} (in {wait_sec/3600:.1f}h)")
            time.sleep(wait_sec)

            runner = SessionRunner(config)
            report, rendered = runner.run(dry_run=args.dry_run)
            if rendered:
                print(rendered)
            if report.warning_message:
                print("Bot paused due to warning. Stopping scheduler.")
                return 2
    except KeyboardInterrupt:
        print("\nScheduler stopped.")
        return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="marco-ig-bot",
        description="Marco's human-paced Instagram bot for finishes, facades, and AI.",
    )
    parser.add_argument(
        "-c", "--config", default="config.yaml", help="Path to config.yaml (default: config.yaml)"
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="Enable debug logging")

    sub = parser.add_subparsers(dest="command", required=True)

    p_run = sub.add_parser("run", help="Run a single Instagram curation session now")
    p_run.add_argument("--dry-run", action="store_true", help="Inspect only; do not click follow/save/like or modify state")
    p_run.add_argument("--skip-follows", action="store_true", help="Skip the follow queue step")
    p_run.add_argument("--skip-search", action="store_true", help="Skip searching, saving, and liking posts")
    p_run.add_argument("--skip-not-interested", action="store_true", help="Skip marking Explore posts Not interested")
    p_run.set_defaults(func=_cmd_run)

    p_status = sub.add_parser("status", help="Show current follow queue, saved count, and pause state")
    p_status.set_defaults(func=_cmd_status)

    p_resume = sub.add_parser("resume", help="Clear safety pause state after resolving a warning/sign-in")
    p_resume.set_defaults(func=_cmd_resume)

    p_add = sub.add_parser("add-follow", help="Add one or more approved Instagram usernames to the follow queue")
    p_add.add_argument("usernames", nargs="+", help="Instagram handles or profile URLs")
    p_add.add_argument("--note", default="Approved by Marco", help="Optional note")
    p_add.set_defaults(func=_cmd_add_follow)

    p_sched = sub.add_parser("schedule", help="Run continuously and trigger nightly at 10:00 PM Dubai time")
    p_sched.add_argument("--dry-run", action="store_true", help="Run scheduled sessions in dry-run mode")
    p_sched.set_defaults(func=_cmd_schedule)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    _configure_logging(args.verbose)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
