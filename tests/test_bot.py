"""Comprehensive unit tests for Marco's Instagram bot."""

from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Optional

import pytest

from bot.browser import FollowOutcome, PostSnapshot, SafetyStopError
from bot.classifier import can_mark_not_interested, evaluate_post, summarize_caption
from bot.config import BotConfig, load_config
from bot.reporter import SessionReportData, render_report
from bot.runner import SessionRunner
from bot.state import BotState, extract_shortcode, normalize_username

REPO_ROOT = Path(__file__).resolve().parent.parent


# ---------------------------------------------------------------------------
# Config & Pre-seeded State Tests
# ---------------------------------------------------------------------------

def test_load_repo_config() -> None:
    cfg = load_config(REPO_ROOT / "config.yaml")
    assert cfg.account.username == "marcomagdy392"
    assert cfg.browser.mode == "cdp"
    assert cfg.schedule.timezone == "Asia/Dubai"
    assert cfg.schedule.run_time == "22:00"
    assert cfg.schedule.days_of_week == [0, 1, 2, 3, 4, 5, 6]
    assert cfg.safety.allow_like is True
    assert cfg.safety.follow_new_relevant_pages is True
    assert cfg.safety.allow_comment is False
    assert cfg.safety.allow_dm is False
    assert cfg.safety.allow_post is False
    assert cfg.safety.allow_unfollow is False


def test_preseeded_state_matches_readme() -> None:
    state = BotState.load(REPO_ROOT / "data" / "state.json")
    assert state.account == "marcomagdy392"
    assert "emirates.glass" in state.followed
    assert len(state.follow_queue) == 14
    assert state.follow_queue[0].username == "emiratesextrusion"
    assert state.follow_queue[1].username == "desertboard"
    assert state.follow_queue[-1].username == "kleidcoar"
    assert len(state.saved_posts) == 13
    assert state.is_post_saved("https://www.instagram.com/p/DhNaJ5wnVm_/")
    assert state.is_post_saved("https://www.instagram.com/p/Dcv4acfiNIZ/")
    assert state.is_ignored("imperium.uae")
    assert state.is_ignored("alucopanelmiddleeastllc")


def test_state_helpers_and_query_rotation(tmp_path: Path) -> None:
    state = BotState()
    assert normalize_username("@Emirates.Glass/") == "emirates.glass"
    assert normalize_username("https://www.instagram.com/icladfacades/?hl=en") == "icladfacades"
    assert extract_shortcode("https://www.instagram.com/p/DfR-n0xik70/") == "DfR-n0xik70"

    assert state.enqueue_follow("newfacade", source="test") is True
    assert state.enqueue_follow("newfacade", source="test") is False  # duplicate
    assert state.enqueue_follow("marcomagdy392", source="test") is False  # self

    pools = {
        "finishes": ["q1", "q2"],
        "facades": ["q3", "q4"],
        "construction_ai": ["q5", "q6"],
        "general_ai": ["q7", "q8"],
    }
    day1 = state.pick_daily_queries(pools, count=4)
    assert [q for _, q in day1] == ["q1", "q3", "q5", "q7"]
    state.record_searches([q for _, q in day1])

    day2 = state.pick_daily_queries(pools, count=4)
    assert [q for _, q in day2] == ["q2", "q4", "q6", "q8"]

    save_path = tmp_path / "state.json"
    state.save(save_path)
    reloaded = BotState.load(save_path)
    assert reloaded.follow_queue[0].username == "newfacade"
    assert reloaded.recent_searches == ["q1", "q3", "q5", "q7"]


# ---------------------------------------------------------------------------
# Classifier & Safety Guardrail Tests
# ---------------------------------------------------------------------------

def test_classifier_approves_gulf_facade_and_construction_ai() -> None:
    ev_facade = evaluate_post(
        "Unitized curtain wall facade with sintered stone cladding for a high-rise residential tower in Dubai.",
        author="dubai_facades",
    )
    assert ev_facade.category == "facades"
    assert ev_facade.should_save is True
    assert ev_facade.should_like is True
    assert ev_facade.gulf_or_highrise_bonus is True
    assert ev_facade.can_mark_not_interested is False
    assert "Dubai Civil Defence approval not confirmed" in ev_facade.site_relevance_hint

    ev_ai = evaluate_post(
        "Using 360 site capture and BIM progress tracking AI to automate PMO project controls.",
        author="contech_lab",
    )
    assert ev_ai.category == "construction_ai"
    assert ev_ai.should_save is True
    assert ev_ai.should_like is True
    assert ev_ai.can_mark_not_interested is False


def test_classifier_skips_spam_and_generic_ai_without_marking_ai_not_interested() -> None:
    ev_spam = evaluate_post(
        "Comment LINK to get the link to our facade PDF! Giveaway!",
        author="spammer",
    )
    assert ev_spam.should_skip is True
    assert ev_spam.should_save is False
    assert ev_spam.can_mark_not_interested is False  # mentions facade -> protected

    ev_generic_ai = evaluate_post(
        "Top 10 AI tools you must know! Save this list of AI tools right now.",
        author="hype_ai",
    )
    assert ev_generic_ai.should_skip is True
    assert ev_generic_ai.should_save is False
    assert ev_generic_ai.can_mark_not_interested is False  # NEVER mark AI Not interested


def test_not_interested_protection_is_ironclad() -> None:
    assert can_mark_not_interested("Funny cat meme and viral dance challenge") is True
    assert can_mark_not_interested("New AI workflow for office teams") is False
    assert can_mark_not_interested("Luxury microcement finishes in residential lobby") is False
    assert can_mark_not_interested("GRC cladding facade system") is False
    assert can_mark_not_interested("Construction scheduling tips") is False


def test_summarize_caption_strips_trailing_hashtags() -> None:
    s = summarize_caption("Unitized curtain wall installation #dubai #facade #architecture")
    assert s == "Unitized curtain wall installation"


# ---------------------------------------------------------------------------
# Mock Browser & Runner Tests
# ---------------------------------------------------------------------------

class FakeInstagramBrowser:
    def __init__(
        self,
        logged_in: bool = True,
        follow_outcomes: Optional[Dict[str, str]] = None,
        search_results: Optional[Dict[str, List[PostSnapshot]]] = None,
        explore_posts: Optional[List[PostSnapshot]] = None,
        raise_warning_on_follow: Optional[str] = None,
    ) -> None:
        self.logged_in = logged_in
        self.follow_outcomes = follow_outcomes or {}
        self.search_results = search_results or {}
        self.explore_posts = explore_posts or []
        self.raise_warning_on_follow = raise_warning_on_follow

        self.follow_calls: List[tuple[str, bool, bool]] = []
        self.saved_urls: List[str] = []
        self.liked_urls: List[str] = []
        self.not_interested_urls: List[str] = []
        self._current_url = ""
        self._post_map: Dict[str, PostSnapshot] = {}
        for snaps in self.search_results.values():
            for s in snaps:
                self._post_map[s.url] = s

    def __enter__(self) -> "FakeInstagramBrowser":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        return None

    def check_logged_in(self, expected_username: str) -> bool:
        return self.logged_in

    def check_for_warnings(self) -> None:
        return None

    def follow_account(
        self, username: str, verify_reload: bool = True, dry_run: bool = False
    ) -> FollowOutcome:
        self.follow_calls.append((username, verify_reload, dry_run))
        if self.raise_warning_on_follow == username:
            raise SafetyStopError("Try Again Later")
        status = self.follow_outcomes.get(username, "dry_run" if dry_run else "followed")
        return FollowOutcome(username=username, status=status)

    def search_posts(self, query: str, max_links: int = 6) -> List[str]:
        return [s.url for s in self.search_results.get(query, [])[:max_links]]

    def inspect_post(self, post_url: str, watch_seconds: float) -> Optional[PostSnapshot]:
        self._current_url = post_url
        return self._post_map.get(post_url)

    def save_current_post(self, dry_run: bool = False) -> bool:
        if not dry_run:
            self.saved_urls.append(self._current_url)
        return True

    def like_current_post(self, dry_run: bool = False) -> bool:
        if not dry_run:
            self.liked_urls.append(self._current_url)
        return True

    def collect_explore_candidates(self, limit: int = 8) -> List[PostSnapshot]:
        return self.explore_posts[:limit]

    def mark_current_post_not_interested(self, post_url: str, dry_run: bool = False) -> bool:
        if not dry_run:
            self.not_interested_urls.append(post_url)
        return True


def _make_test_config(tmp_path: Path) -> BotConfig:
    cfg = load_config(REPO_ROOT / "config.yaml")
    cfg.base_dir = tmp_path
    cfg.paths.state_file = str(tmp_path / "state.json")
    cfg.paths.reports_dir = str(tmp_path / "reports")
    cfg.limits.delay_between_actions_min = 0.0
    cfg.limits.delay_between_actions_max = 0.0
    cfg.limits.delay_between_follows_min = 0.0
    cfg.limits.delay_between_follows_max = 0.0
    cfg.limits.watch_post_min = 0.0
    cfg.limits.watch_post_max = 0.0
    cfg.search_queries = {
        "facades": ["facade query"],
        "construction_ai": ["ai query"],
    }
    cfg.limits.searches_per_session = 2
    return cfg


def test_runner_happy_path_follows_saves_likes_and_filters_explore(tmp_path: Path) -> None:
    cfg = _make_test_config(tmp_path)
    state = BotState()
    state.enqueue_follow("acc1", "approved")
    state.enqueue_follow("acc2", "approved")

    post_facade = PostSnapshot(
        url="https://www.instagram.com/p/NEWFACADE1/",
        shortcode="NEWFACADE1",
        author="new_facade_maker",
        caption="Ventilated sintered stone facade system installed on Dubai residential tower.",
    )
    post_ai = PostSnapshot(
        url="https://www.instagram.com/p/NEWAI0001/",
        shortcode="NEWAI0001",
        author="site_ai_tech",
        caption="Construction AI progress tracking with 360 capture and BIM integration.",
    )
    explore_irrelevant = PostSnapshot(
        url="https://www.instagram.com/p/MEME123/",
        shortcode="MEME123",
        author="random_memes",
        caption="Hilarious viral dance prank meme compilation!",
    )
    explore_ai_protected = PostSnapshot(
        url="https://www.instagram.com/p/PROTECTED1/",
        shortcode="PROTECTED1",
        author="ai_daily",
        caption="Quick AI tip for engineers",
    )

    fake_browser = FakeInstagramBrowser(
        logged_in=True,
        search_results={"facade query": [post_facade], "ai query": [post_ai]},
        explore_posts=[explore_irrelevant, explore_ai_protected],
    )

    runner = SessionRunner(
        config=cfg,
        state=state,
        browser_factory=lambda _c: fake_browser,
        sleep_fn=lambda _s: None,
    )
    report, rendered = runner.run(dry_run=False)

    assert rendered is not None
    # First follow must verify with reload; subsequent ones don't need reload probe
    assert fake_browser.follow_calls[0] == ("acc1", True, False)
    assert fake_browser.follow_calls[1] == ("acc2", False, False)
    # Newly saved post authors were also followed since daily limit (5) wasn't reached
    assert set(report.followed_accounts) == {"acc1", "acc2", "new_facade_maker", "site_ai_tech"}
    assert len(report.saved_finds) == 2
    assert report.liked_count == 2
    assert fake_browser.not_interested_urls == ["https://www.instagram.com/p/MEME123/"]
    assert "Today's Finds" in rendered
    assert "Accounts Followed" in rendered


def test_runner_stops_following_when_probe_does_not_stick(tmp_path: Path) -> None:
    cfg = _make_test_config(tmp_path)
    state = BotState()
    state.enqueue_follow("emiratesextrusion", "approved")
    state.enqueue_follow("desertboard", "approved")

    fake_browser = FakeInstagramBrowser(
        logged_in=True,
        follow_outcomes={"emiratesextrusion": "did_not_stick"},
    )
    runner = SessionRunner(
        config=cfg,
        state=state,
        browser_factory=lambda _c: fake_browser,
        sleep_fn=lambda _s: None,
    )
    report, rendered = runner.run(skip_search=True, skip_not_interested=True)

    assert report.follow_probe_failed_user == "emiratesextrusion"
    assert report.followed_accounts == []
    # Must NOT attempt desertboard after probe failed
    assert len(fake_browser.follow_calls) == 1
    assert rendered is not None and "did not stay after reloading" in rendered


def test_runner_stops_immediately_when_signed_out(tmp_path: Path) -> None:
    cfg = _make_test_config(tmp_path)
    state = BotState()
    state.enqueue_follow("desertboard", "approved")

    fake_browser = FakeInstagramBrowser(logged_in=False)
    runner = SessionRunner(
        config=cfg,
        state=state,
        browser_factory=lambda _c: fake_browser,
        sleep_fn=lambda _s: None,
    )
    report, rendered = runner.run()

    assert report.signed_out is True
    assert fake_browser.follow_calls == []
    assert rendered is not None and "signed out" in rendered.lower()


def test_runner_pauses_future_sessions_on_instagram_warning(tmp_path: Path) -> None:
    cfg = _make_test_config(tmp_path)
    state = BotState()
    state.enqueue_follow("desertboard", "approved")

    fake_browser = FakeInstagramBrowser(
        logged_in=True, raise_warning_on_follow="desertboard"
    )
    runner = SessionRunner(
        config=cfg,
        state=state,
        browser_factory=lambda _c: fake_browser,
        sleep_fn=lambda _s: None,
    )
    report1, rendered1 = runner.run()
    assert report1.warning_message is not None
    assert state.paused_reason is not None
    assert rendered1 is not None and "paused" in rendered1.lower()

    # Subsequent run must NOT even open the browser while paused
    called = False

    def fail_if_opened(_c):
        nonlocal called
        called = True
        return fake_browser

    runner2 = SessionRunner(config=cfg, state=state, browser_factory=fail_if_opened)
    report2, _ = runner2.run()
    assert called is False
    assert report2.warning_message is not None


def test_reporter_silent_when_nothing_happened() -> None:
    data = SessionReportData(date_str="Friday, 25 December 2026", account="marcomagdy392")
    assert render_report(data) is None
