"""Session runner implementing Marco's exact daily Order of Work and safety rules."""

from __future__ import annotations

import logging
import random
import time
from datetime import datetime
from typing import Callable, List, Optional
from zoneinfo import ZoneInfo

from bot.browser import (
    InstagramBrowserProtocol,
    PlaywrightInstagramBrowser,
    SafetyStopError,
)
from bot.classifier import can_mark_not_interested, evaluate_post, summarize_caption
from bot.config import BotConfig
from bot.reporter import (
    FoundPostReportItem,
    SessionReportData,
    render_report,
    save_report,
)
from bot.state import BotState

logger = logging.getLogger(__name__)


class SessionRunner:
    """Runs one human-paced Instagram curation session."""

    def __init__(
        self,
        config: BotConfig,
        state: Optional[BotState] = None,
        browser_factory: Optional[Callable[[BotConfig], InstagramBrowserProtocol]] = None,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self.config = config
        self.state = state if state is not None else BotState.load(config.state_path)
        self.browser_factory = browser_factory or PlaywrightInstagramBrowser
        self.sleep_fn = sleep_fn

    def _pause(self, lo: float, hi: float) -> None:
        if hi > 0:
            self.sleep_fn(random.uniform(lo, hi))

    def run(
        self,
        dry_run: bool = False,
        skip_follows: bool = False,
        skip_search: bool = False,
        skip_not_interested: bool = False,
    ) -> tuple[SessionReportData, Optional[str]]:
        tz = ZoneInfo(self.config.schedule.timezone)
        today_str = datetime.now(tz).strftime("%A, %d %B %Y")
        report = SessionReportData(
            date_str=today_str,
            account=self.config.account.username,
            dry_run=dry_run,
        )

        # Hard stop if a previous session paused due to an Instagram warning/check
        if self.state.paused_reason:
            report.warning_message = (
                f"Bot is currently paused since {self.state.paused_at}: "
                f"{self.state.paused_reason}"
            )
            rendered = render_report(report)
            return report, rendered

        limits = self.config.limits
        safety = self.config.safety
        follows_today = 0
        follow_blocked_today = False
        likes_today = 0
        posts_opened = 0

        try:
            with self.browser_factory(self.config) as browser:
                # Step 1: Check sign-in
                if not browser.check_logged_in(self.config.account.username):
                    report.signed_out = True
                    rendered = render_report(report)
                    if rendered:
                        save_report(
                            rendered,
                            self.config.reports_path,
                            self.config.schedule.timezone,
                            dry_run=dry_run,
                        )
                    return report, rendered

                # Step 2–4: Follow probe + paced queue processing
                if not skip_follows and self.state.follow_queue:
                    follows_today, follow_blocked_today = self._process_follow_queue(
                        browser=browser,
                        report=report,
                        follows_today=follows_today,
                        verify_first=safety.verify_first_follow_with_reload,
                        dry_run=dry_run,
                    )

                # Step 5: Varied searches, watch, save, and (if approved) like best posts
                newly_discovered_authors: List[str] = []
                if not skip_search:
                    daily_queries = self.state.pick_daily_queries(
                        self.config.search_queries,
                        count=limits.searches_per_session,
                    )
                    for category, query in daily_queries:
                        if posts_opened >= limits.max_posts_opened:
                            break
                        if len(report.saved_finds) >= limits.max_posts_saved:
                            break

                        report.searches_run.append(query)
                        links = browser.search_posts(query, max_links=5)
                        for url in links:
                            if posts_opened >= limits.max_posts_opened:
                                break
                            if len(report.saved_finds) >= limits.max_posts_saved:
                                break
                            if self.state.is_post_saved(url):
                                continue

                            watch_sec = random.uniform(
                                limits.watch_post_min, limits.watch_post_max
                            )
                            snap = browser.inspect_post(url, watch_seconds=watch_sec)
                            posts_opened += 1
                            if snap is None:
                                continue

                            ev = evaluate_post(
                                caption=snap.caption,
                                author=snap.author,
                                query_category=category,
                            )
                            if ev.should_skip or not ev.should_save:
                                continue

                            saved_ok = browser.save_current_post(dry_run=dry_run)
                            if not saved_ok:
                                continue

                            liked_ok = False
                            if (
                                safety.allow_like
                                and ev.should_like
                                and likes_today < limits.max_likes_per_day
                            ):
                                liked_ok = browser.like_current_post(dry_run=dry_run)
                                if liked_ok:
                                    likes_today += 1
                                    report.liked_count += 1

                            title = summarize_caption(snap.caption)
                            report.saved_finds.append(
                                FoundPostReportItem(
                                    url=snap.url,
                                    title=title,
                                    author=snap.author,
                                    category=ev.category,
                                    site_relevance=ev.site_relevance_hint,
                                    liked=liked_ok,
                                )
                            )

                            if not dry_run:
                                self.state.record_saved_post(
                                    url=snap.url,
                                    author=snap.author,
                                    category=ev.category,
                                    title=title,
                                    notes=ev.site_relevance_hint,
                                    liked=liked_ok,
                                    tz_name=self.config.schedule.timezone,
                                )

                            if snap.author and safety.follow_new_relevant_pages:
                                newly_discovered_authors.append(snap.author)

                            self._pause(
                                limits.delay_between_actions_min,
                                limits.delay_between_actions_max,
                            )

                    if not dry_run and report.searches_run:
                        self.state.record_searches(report.searches_run)

                # Step 6: Enqueue authors of newly saved posts & follow if daily limit allows
                if newly_discovered_authors and safety.follow_new_relevant_pages:
                    today_tag = f"saved_post_{datetime.now(tz).strftime('%Y-%m-%d')}"
                    for author in newly_discovered_authors:
                        if not dry_run:
                            added = self.state.enqueue_follow(
                                author, source=today_tag, note="Author of saved relevant post"
                            )
                            if added:
                                report.queued_for_next_session.append(author)
                        else:
                            if not self.state.is_followed(author):
                                report.queued_for_next_session.append(author)

                    if (
                        not skip_follows
                        and not follow_blocked_today
                        and follows_today < limits.max_follows_per_day
                        and self.state.follow_queue
                    ):
                        follows_today, follow_blocked_today = self._process_follow_queue(
                            browser=browser,
                            report=report,
                            follows_today=follows_today,
                            verify_first=(follows_today == 0 and safety.verify_first_follow_with_reload),
                            dry_run=dry_run,
                        )
                        # Remove any newly followed authors from the "queued for next session" list
                        followed_set = set(report.followed_accounts)
                        report.queued_for_next_session = [
                            u for u in report.queued_for_next_session if u not in followed_set
                        ]

                # Step 7: Mark clearly irrelevant Explore posts "Not interested"
                if not skip_not_interested and limits.max_not_interested > 0:
                    candidates = browser.collect_explore_candidates(
                        limit=limits.max_not_interested + 3
                    )
                    for snap in candidates:
                        if report.not_interested_count >= limits.max_not_interested:
                            break
                        combined_text = f"{snap.author} {snap.caption}"
                        if not can_mark_not_interested(combined_text):
                            continue
                        ev = evaluate_post(snap.caption, snap.author)
                        if ev.can_mark_not_interested:
                            marked = browser.mark_current_post_not_interested(
                                snap.url, dry_run=dry_run
                            )
                            if marked:
                                report.not_interested_count += 1
                                self._pause(
                                    limits.delay_between_actions_min,
                                    limits.delay_between_actions_max,
                                )

        except SafetyStopError as exc:
            logger.error("Safety stop triggered: %s", exc)
            report.warning_message = str(exc)
            if not dry_run and safety.stop_on_warning:
                self.state.set_paused(str(exc), tz_name=self.config.schedule.timezone)

        # Step 8: Persist state & save report
        if not dry_run:
            self.state.record_session(
                {
                    "timestamp": datetime.now(tz).isoformat(timespec="seconds"),
                    "searches": report.searches_run,
                    "saved": len(report.saved_finds),
                    "liked": report.liked_count,
                    "followed": report.followed_accounts,
                    "not_interested": report.not_interested_count,
                    "warning": report.warning_message,
                    "signed_out": report.signed_out,
                }
            )
            self.state.save(self.config.state_path)

        rendered = render_report(report)
        if rendered:
            save_report(
                rendered,
                self.config.reports_path,
                self.config.schedule.timezone,
                dry_run=dry_run,
            )
        return report, rendered

    def _process_follow_queue(
        self,
        browser: InstagramBrowserProtocol,
        report: SessionReportData,
        follows_today: int,
        verify_first: bool,
        dry_run: bool,
    ) -> tuple[int, bool]:
        """Work slowly through follow_queue up to max_follows_per_day."""
        limits = self.config.limits
        queue_snapshot = list(self.state.follow_queue)
        probed = not verify_first

        for item in queue_snapshot:
            if follows_today >= limits.max_follows_per_day:
                break

            should_verify = not probed
            outcome = browser.follow_account(
                item.username,
                verify_reload=should_verify,
                dry_run=dry_run,
            )

            if outcome.status == "already_following":
                report.already_following_skipped.append(item.username)
                if not dry_run:
                    self.state.mark_followed(item.username)
                continue

            if outcome.status == "not_found":
                if not dry_run:
                    self.state.remove_from_queue(item.username)
                continue

            if outcome.status == "did_not_stick":
                report.follow_probe_failed_user = item.username
                # Do NOT follow anyone else today (per section 5 step 3)
                return follows_today, True

            if outcome.status in ("followed", "dry_run"):
                probed = True
                follows_today += 1
                report.followed_accounts.append(item.username)
                if not dry_run:
                    self.state.mark_followed(item.username)

                if follows_today < limits.max_follows_per_day:
                    self._pause(
                        limits.delay_between_follows_min,
                        limits.delay_between_follows_max,
                    )

        return follows_today, False
