"""Persistent JSON state manager for follow queue, saved posts, and session history."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo


SHORTCODE_RE = re.compile(r"instagram\.com/(?:p|reel|reels|tv)/([A-Za-z0-9_-]+)")


def extract_shortcode(url: str) -> str:
    """Extract Instagram post/reel shortcode from a URL, or return normalized URL."""
    match = SHORTCODE_RE.search(url or "")
    if match:
        return match.group(1)
    return (url or "").strip().rstrip("/")


def normalize_username(username: str) -> str:
    """Normalize an Instagram handle (lowercase, strip leading @ and slashes)."""
    clean = (username or "").strip().lower()
    if "instagram.com/" in clean:
        clean = clean.split("instagram.com/", 1)[1].split("?", 1)[0]
    return clean.strip("@/ ")


@dataclass
class FollowQueueItem:
    username: str
    source: str = "discovered"
    note: str = ""

    def to_dict(self) -> Dict[str, str]:
        return {"username": self.username, "source": self.source, "note": self.note}


@dataclass
class SavedPostRecord:
    shortcode: str
    url: str
    author: str
    category: str
    title: str
    saved_at: str
    notes: str = ""
    liked: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "shortcode": self.shortcode,
            "url": self.url,
            "author": self.author,
            "category": self.category,
            "title": self.title,
            "saved_at": self.saved_at,
            "notes": self.notes,
            "liked": self.liked,
        }


@dataclass
class BotState:
    account: str = "marcomagdy392"
    paused_reason: Optional[str] = None
    paused_at: Optional[str] = None
    followed: List[str] = field(default_factory=list)
    follow_queue: List[FollowQueueItem] = field(default_factory=list)
    ignored_accounts: List[str] = field(default_factory=list)
    saved_posts: List[SavedPostRecord] = field(default_factory=list)
    recent_searches: List[str] = field(default_factory=list)
    sessions: List[Dict[str, Any]] = field(default_factory=list)

    @classmethod
    def load(cls, path: Path) -> "BotState":
        if not path.exists():
            return cls()
        with path.open("r", encoding="utf-8") as f:
            raw = json.load(f)

        queue = [
            FollowQueueItem(
                username=normalize_username(item["username"]),
                source=item.get("source", "unknown"),
                note=item.get("note", ""),
            )
            for item in raw.get("follow_queue", [])
            if item.get("username")
        ]
        saved = [
            SavedPostRecord(
                shortcode=item.get("shortcode") or extract_shortcode(item.get("url", "")),
                url=item.get("url", ""),
                author=normalize_username(item.get("author", "")),
                category=item.get("category", "general"),
                title=item.get("title", ""),
                saved_at=item.get("saved_at", ""),
                notes=item.get("notes", ""),
                liked=bool(item.get("liked", False)),
            )
            for item in raw.get("saved_posts", [])
        ]
        return cls(
            account=normalize_username(raw.get("account", "marcomagdy392")),
            paused_reason=raw.get("paused_reason"),
            paused_at=raw.get("paused_at"),
            followed=[normalize_username(u) for u in raw.get("followed", []) if u],
            follow_queue=queue,
            ignored_accounts=[
                normalize_username(u) for u in raw.get("ignored_accounts", []) if u
            ],
            saved_posts=saved,
            recent_searches=list(raw.get("recent_searches", [])),
            sessions=list(raw.get("sessions", [])),
        )

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "account": self.account,
            "paused_reason": self.paused_reason,
            "paused_at": self.paused_at,
            "followed": self.followed,
            "follow_queue": [item.to_dict() for item in self.follow_queue],
            "ignored_accounts": self.ignored_accounts,
            "saved_posts": [post.to_dict() for post in self.saved_posts],
            "recent_searches": self.recent_searches[-40:],
            "sessions": self.sessions[-60:],
        }
        tmp_path = path.with_suffix(".tmp")
        with tmp_path.open("w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2, ensure_ascii=False)
        tmp_path.replace(path)

    def is_followed(self, username: str) -> bool:
        return normalize_username(username) in set(self.followed)

    def is_ignored(self, username: str) -> bool:
        return normalize_username(username) in set(self.ignored_accounts)

    def is_queued(self, username: str) -> bool:
        u = normalize_username(username)
        return any(item.username == u for item in self.follow_queue)

    def enqueue_follow(self, username: str, source: str, note: str = "") -> bool:
        """Add an account to the follow queue if not already followed, ignored, or queued."""
        u = normalize_username(username)
        if not u or u == self.account:
            return False
        if self.is_followed(u) or self.is_ignored(u) or self.is_queued(u):
            return False
        self.follow_queue.append(FollowQueueItem(username=u, source=source, note=note))
        return True

    def mark_followed(self, username: str) -> None:
        """Mark an account as followed and remove it from the follow queue."""
        u = normalize_username(username)
        if not u:
            return
        if u not in self.followed:
            self.followed.append(u)
        self.follow_queue = [item for item in self.follow_queue if item.username != u]

    def remove_from_queue(self, username: str) -> None:
        u = normalize_username(username)
        self.follow_queue = [item for item in self.follow_queue if item.username != u]

    def is_post_saved(self, url_or_shortcode: str) -> bool:
        code = extract_shortcode(url_or_shortcode)
        if not code:
            return False
        return any(p.shortcode == code for p in self.saved_posts)

    def record_saved_post(
        self,
        url: str,
        author: str,
        category: str,
        title: str,
        notes: str = "",
        liked: bool = False,
        tz_name: str = "Asia/Dubai",
    ) -> SavedPostRecord:
        code = extract_shortcode(url)
        now_iso = datetime.now(ZoneInfo(tz_name)).isoformat(timespec="seconds")
        record = SavedPostRecord(
            shortcode=code,
            url=url,
            author=normalize_username(author),
            category=category,
            title=title,
            saved_at=now_iso,
            notes=notes,
            liked=liked,
        )
        if not self.is_post_saved(code):
            self.saved_posts.append(record)
        return record

    def set_paused(self, reason: str, tz_name: str = "Asia/Dubai") -> None:
        self.paused_reason = reason
        self.paused_at = datetime.now(ZoneInfo(tz_name)).isoformat(timespec="seconds")

    def clear_paused(self) -> None:
        self.paused_reason = None
        self.paused_at = None

    def pick_daily_queries(
        self,
        query_pools: Dict[str, List[str]],
        count: int = 4,
    ) -> List[tuple[str, str]]:
        """Pick varied (category, query) pairs avoiding recently used searches."""
        recent = set(self.recent_searches[-12:])
        chosen: List[tuple[str, str]] = []
        categories = [cat for cat, qs in query_pools.items() if qs]
        if not categories or count <= 0:
            return chosen

        # Round-robin across categories so every session covers finishes, facades, construction AI, general AI
        idx = 0
        attempts = 0
        max_attempts = count * max(len(categories), 1) * 3
        used_today: set[str] = set()

        while len(chosen) < count and attempts < max_attempts:
            cat = categories[idx % len(categories)]
            idx += 1
            attempts += 1
            pool = query_pools.get(cat, [])
            # Prefer queries not in recent history and not used today
            candidates = [q for q in pool if q not in recent and q not in used_today]
            if not candidates:
                candidates = [q for q in pool if q not in used_today]
            if candidates:
                q = candidates[0]
                chosen.append((cat, q))
                used_today.add(q)

        return chosen

    def record_searches(self, queries: List[str]) -> None:
        for q in queries:
            if q:
                self.recent_searches.append(q)
        self.recent_searches = self.recent_searches[-40:]

    def record_session(self, summary: Dict[str, Any]) -> None:
        self.sessions.append(summary)
        self.sessions = self.sessions[-60:]
