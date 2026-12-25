"""Playwright browser controller for Instagram with strict tab isolation and safety checks.

Key safety guarantees:
- Connects to Marco's existing Chrome/Edge over CDP (or optional persistent profile).
- Opens ONE new tab exclusively for Instagram and closes ONLY that tab on exit.
  Never navigates, inspects, or closes any other tab (e.g. Marina's sessions or LinkedIn).
- Never bypasses warnings, rate limits, identity checks, or CAPTCHAs — immediately
  raises SafetyStopError so the session halts and pauses future runs.
- Never comments, DMs, posts, unfollows, or edits account settings.
"""

from __future__ import annotations

import logging
import random
import re
import time
from dataclasses import dataclass
from typing import List, Optional, Protocol
from urllib.parse import quote

from bot.config import BotConfig
from bot.state import extract_shortcode, normalize_username

logger = logging.getLogger(__name__)

INSTAGRAM_HOME = "https://www.instagram.com/"
INSTAGRAM_EXPLORE = "https://www.instagram.com/explore/"

# Patterns indicating Instagram warnings, action blocks, or identity checks
WARNING_TEXT_PATTERNS = [
    re.compile(r"try again later", re.I),
    re.compile(r"we restrict certain activity", re.I),
    re.compile(r"we suspect automated behavior", re.I),
    re.compile(r"action blocked", re.I),
    re.compile(r"confirm it'?s you", re.I),
    re.compile(r"help us confirm you own this account", re.I),
    re.compile(r"suspicious login attempt", re.I),
    re.compile(r"your account has been (temporarily )?locked", re.I),
    re.compile(r"we'?ve detected unusual activity", re.I),
    re.compile(r"enter the security code", re.I),
]

WARNING_URL_FRAGMENTS = (
    "/challenge/",
    "/accounts/suspended/",
    "/consent/",
    "/checkpoint/",
)


class SafetyStopError(RuntimeError):
    """Raised immediately when Instagram shows a warning, limit, or identity check."""


class SignedOutError(RuntimeError):
    """Raised when the Instagram account is signed out."""


@dataclass
class PostSnapshot:
    url: str
    shortcode: str
    author: str
    caption: str


@dataclass
class FollowOutcome:
    username: str
    status: str  # "followed", "already_following", "not_found", "did_not_stick", "dry_run"
    detail: str = ""


class InstagramBrowserProtocol(Protocol):
    """Interface implemented by PlaywrightInstagramBrowser and mocked in tests."""

    def __enter__(self) -> "InstagramBrowserProtocol": ...
    def __exit__(self, exc_type, exc, tb) -> None: ...
    def check_logged_in(self, expected_username: str) -> bool: ...
    def check_for_warnings(self) -> None: ...
    def follow_account(
        self, username: str, verify_reload: bool = True, dry_run: bool = False
    ) -> FollowOutcome: ...
    def search_posts(self, query: str, max_links: int = 6) -> List[str]: ...
    def inspect_post(self, post_url: str, watch_seconds: float) -> Optional[PostSnapshot]: ...
    def save_current_post(self, dry_run: bool = False) -> bool: ...
    def like_current_post(self, dry_run: bool = False) -> bool: ...
    def collect_explore_candidates(self, limit: int = 8) -> List[PostSnapshot]: ...
    def mark_current_post_not_interested(self, post_url: str, dry_run: bool = False) -> bool: ...


class PlaywrightInstagramBrowser:
    """Manages a single dedicated Instagram tab via Playwright CDP or persistent context."""

    def __init__(self, config: BotConfig) -> None:
        self.config = config
        self._pw = None
        self._browser = None
        self._context = None
        self._page = None
        self._owns_context = False

    def __enter__(self) -> "PlaywrightInstagramBrowser":
        from playwright.sync_api import sync_playwright

        self._pw = sync_playwright().start()
        bcfg = self.config.browser

        if bcfg.mode == "cdp":
            logger.info("Connecting to shared browser via CDP at %s", bcfg.cdp_url)
            self._browser = self._pw.chromium.connect_over_cdp(bcfg.cdp_url)
            contexts = self._browser.contexts
            self._context = contexts[0] if contexts else self._browser.new_context()
            self._owns_context = False
        else:
            user_data = str((self.config.base_dir / bcfg.user_data_dir).resolve())
            logger.info("Launching persistent browser profile at %s", user_data)
            self._context = self._pw.chromium.launch_persistent_context(
                user_data_dir=user_data,
                channel=bcfg.channel or None,
                headless=bcfg.headless,
                viewport={"width": 1280, "height": 900},
            )
            self._owns_context = True

        # Open ONE dedicated tab for Instagram — never touch existing tabs
        self._page = self._context.new_page()
        self._page.set_default_timeout(bcfg.page_timeout_ms)
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        try:
            if self._page is not None and not self._page.is_closed():
                self._page.close()
        except Exception:
            pass
        try:
            if self._owns_context and self._context is not None:
                self._context.close()
        except Exception:
            pass
        try:
            if self._pw is not None:
                self._pw.stop()
        except Exception:
            pass

    @property
    def page(self):
        if self._page is None:
            raise RuntimeError("Browser tab is not open. Use 'with PlaywrightInstagramBrowser(...):'")
        return self._page

    def _human_sleep(self, lo: float, hi: float) -> None:
        time.sleep(random.uniform(lo, hi))

    def check_for_warnings(self) -> None:
        """Inspect URL and visible text for Instagram warnings, limits, or challenges."""
        url = (self.page.url or "").lower()
        for frag in WARNING_URL_FRAGMENTS:
            if frag in url:
                raise SafetyStopError(f"Instagram challenge/warning URL detected: {url}")

        try:
            body_text = self.page.locator("body").inner_text(timeout=4000)
        except Exception:
            return

        for pat in WARNING_TEXT_PATTERNS:
            m = pat.search(body_text)
            if m:
                raise SafetyStopError(f"Instagram warning detected: '{m.group(0)}'")

    def check_logged_in(self, expected_username: str) -> bool:
        """Navigate to Instagram home and confirm the expected account is signed in."""
        self.page.goto(INSTAGRAM_HOME, wait_until="domcontentloaded")
        self._human_sleep(2.5, 4.5)
        self.check_for_warnings()

        url = (self.page.url or "").lower()
        if "/accounts/login" in url:
            return False

        # Login form visible -> signed out
        if self.page.locator("input[name='username']").count() > 0:
            return False

        # Verify profile link or nav bar is present
        expected = normalize_username(expected_username)
        profile_link = self.page.locator(f"a[href='/{expected}/']")
        if profile_link.count() > 0:
            return True

        # Fallback: check for logged-in navigation icons (Home / Search / Explore)
        nav_logged_in = self.page.locator("nav, a[href='/explore/'], svg[aria-label='Home']")
        return nav_logged_in.count() > 0

    def follow_account(
        self, username: str, verify_reload: bool = True, dry_run: bool = False
    ) -> FollowOutcome:
        """Visit a profile, skip if already followed, follow, and optionally reload to verify."""
        user = normalize_username(username)
        profile_url = f"https://www.instagram.com/{user}/"
        self.page.goto(profile_url, wait_until="domcontentloaded")
        self._human_sleep(2.5, 4.5)
        self.check_for_warnings()

        # Check if page doesn't exist
        try:
            body = self.page.locator("body").inner_text(timeout=4000)
            if "sorry, this page isn't available" in body.lower():
                return FollowOutcome(username=user, status="not_found", detail="Page unavailable")
        except Exception:
            pass

        # Check if already following or requested
        following_btn = self.page.locator(
            "header button:has-text('Following'), header button:has-text('Requested')"
        )
        if following_btn.count() > 0:
            return FollowOutcome(username=user, status="already_following")

        follow_btn = self.page.locator(
            "header button:has-text('Follow'):not(:has-text('Following'))"
        ).first
        if follow_btn.count() == 0:
            return FollowOutcome(username=user, status="not_found", detail="Follow button not found")

        if dry_run:
            return FollowOutcome(username=user, status="dry_run", detail="Would click Follow")

        follow_btn.click()
        self._human_sleep(2.5, 4.5)
        self.check_for_warnings()

        if verify_reload:
            self.page.reload(wait_until="domcontentloaded")
            self._human_sleep(2.5, 4.5)
            self.check_for_warnings()
            still_following = self.page.locator(
                "header button:has-text('Following'), header button:has-text('Requested')"
            )
            if still_following.count() == 0:
                return FollowOutcome(
                    username=user,
                    status="did_not_stick",
                    detail="Follow did not persist after reload",
                )

        return FollowOutcome(username=user, status="followed")

    def search_posts(self, query: str, max_links: int = 6) -> List[str]:
        """Search Instagram for a keyword/tag query and return candidate post/reel URLs."""
        # Try Instagram Explore keyword search URL first; fallback to hashtag explore
        encoded = quote(query)
        search_url = f"https://www.instagram.com/explore/search/keyword/?q={encoded}"
        self.page.goto(search_url, wait_until="domcontentloaded")
        self._human_sleep(3.0, 5.5)
        self.check_for_warnings()

        links = self._extract_post_links(max_links=max_links)
        if not links:
            # Fallback to hashtag page (compact slug of query)
            tag = re.sub(r"[^a-z0-9]", "", query.lower())
            if tag:
                self.page.goto(
                    f"https://www.instagram.com/explore/tags/{tag}/",
                    wait_until="domcontentloaded",
                )
                self._human_sleep(3.0, 5.0)
                self.check_for_warnings()
                links = self._extract_post_links(max_links=max_links)

        return links

    def _extract_post_links(self, max_links: int = 6) -> List[str]:
        anchors = self.page.locator("a[href*='/p/'], a[href*='/reel/']")
        total = min(anchors.count(), max_links * 3)
        seen: set[str] = set()
        results: List[str] = []
        for i in range(total):
            href = anchors.nth(i).get_attribute("href") or ""
            if not href:
                continue
            full = href if href.startswith("http") else f"https://www.instagram.com{href}"
            code = extract_shortcode(full)
            if code and code not in seen:
                seen.add(code)
                results.append(full.split("?", 1)[0])
                if len(results) >= max_links:
                    break
        return results

    def inspect_post(self, post_url: str, watch_seconds: float) -> Optional[PostSnapshot]:
        """Open a post/reel, watch for human-paced duration, and extract author + caption."""
        self.page.goto(post_url, wait_until="domcontentloaded")
        self._human_sleep(max(2.0, watch_seconds * 0.6), max(3.5, watch_seconds))
        self.check_for_warnings()

        shortcode = extract_shortcode(post_url)
        author = self._extract_post_author()
        caption = self._extract_post_caption()
        return PostSnapshot(
            url=post_url,
            shortcode=shortcode,
            author=author,
            caption=caption,
        )

    def _extract_post_author(self) -> str:
        # Look for header author link inside the main article
        selectors = [
            "article header a[href^='/']",
            "main header a[href^='/']",
            "a[role='link'][href^='/']",
        ]
        skip_paths = {"explore", "reels", "direct", "accounts", "p", "reel", "stories"}
        for sel in selectors:
            loc = self.page.locator(sel)
            for i in range(min(loc.count(), 5)):
                href = (loc.nth(i).get_attribute("href") or "").strip("/")
                if href and "/" not in href and href.lower() not in skip_paths:
                    return normalize_username(href)
        return ""

    def _extract_post_caption(self) -> str:
        selectors = [
            "article h1",
            "article ul li span",
            "meta[name='description']",
        ]
        for sel in selectors:
            try:
                loc = self.page.locator(sel).first
                if loc.count() == 0:
                    continue
                if sel.startswith("meta"):
                    text = loc.get_attribute("content") or ""
                else:
                    text = loc.inner_text(timeout=2000)
                if text and len(text.strip()) > 10:
                    return text.strip()
            except Exception:
                continue
        return ""

    def save_current_post(self, dry_run: bool = False) -> bool:
        """Click the Save/Bookmark button on the currently open post (idempotent)."""
        already_saved = self.page.locator(
            "svg[aria-label='Remove'], button[aria-label='Remove']"
        )
        if already_saved.count() > 0:
            return True

        save_btn = self.page.locator(
            "svg[aria-label='Save'], button[aria-label='Save']"
        ).first
        if save_btn.count() == 0:
            return False

        if dry_run:
            return True

        save_btn.click()
        self._human_sleep(1.2, 2.5)
        self.check_for_warnings()
        return True

    def like_current_post(self, dry_run: bool = False) -> bool:
        """Click the Like button on the currently open post (idempotent, never unlike)."""
        already_liked = self.page.locator(
            "article svg[aria-label='Unlike'], main svg[aria-label='Unlike']"
        )
        if already_liked.count() > 0:
            return True

        like_btn = self.page.locator(
            "article svg[aria-label='Like'], main svg[aria-label='Like']"
        ).first
        if like_btn.count() == 0:
            return False

        if dry_run:
            return True

        like_btn.click()
        self._human_sleep(1.2, 2.5)
        self.check_for_warnings()
        return True

    def collect_explore_candidates(self, limit: int = 8) -> List[PostSnapshot]:
        """Visit Explore and sample a few post links to check for clearly irrelevant items."""
        self.page.goto(INSTAGRAM_EXPLORE, wait_until="domcontentloaded")
        self._human_sleep(2.5, 4.5)
        self.check_for_warnings()

        links = self._extract_post_links(max_links=limit)
        snapshots: List[PostSnapshot] = []
        for url in links[:limit]:
            snap = self.inspect_post(url, watch_seconds=2.5)
            if snap:
                snapshots.append(snap)
        return snapshots

    def mark_current_post_not_interested(self, post_url: str, dry_run: bool = False) -> bool:
        """Open a post's '...' menu and click 'Not interested' when available."""
        if (self.page.url or "").split("?", 1)[0] != post_url.split("?", 1)[0]:
            self.page.goto(post_url, wait_until="domcontentloaded")
            self._human_sleep(2.0, 3.5)
            self.check_for_warnings()

        more_btn = self.page.locator(
            "svg[aria-label='More options'], button[aria-label='More options']"
        ).first
        if more_btn.count() == 0:
            return False

        if dry_run:
            return True

        more_btn.click()
        self._human_sleep(1.0, 2.0)

        not_int_btn = self.page.locator(
            "button:has-text('Not interested'), div[role='button']:has-text('Not interested')"
        ).first
        if not_int_btn.count() == 0:
            # Close menu gracefully
            self.page.keyboard.press("Escape")
            return False

        not_int_btn.click()
        self._human_sleep(1.5, 3.0)
        self.check_for_warnings()
        return True
