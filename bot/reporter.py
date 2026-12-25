"""Warm, brief, phone-friendly Markdown & terminal reporter for Marco."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import List, Optional
from zoneinfo import ZoneInfo


@dataclass
class FoundPostReportItem:
    url: str
    title: str
    author: str
    category: str
    site_relevance: str
    liked: bool = False


@dataclass
class SessionReportData:
    date_str: str
    account: str
    dry_run: bool = False
    signed_out: bool = False
    warning_message: Optional[str] = None
    follow_probe_failed_user: Optional[str] = None
    followed_accounts: List[str] = field(default_factory=list)
    already_following_skipped: List[str] = field(default_factory=list)
    saved_finds: List[FoundPostReportItem] = field(default_factory=list)
    liked_count: int = 0
    searches_run: List[str] = field(default_factory=list)
    not_interested_count: int = 0
    queued_for_next_session: List[str] = field(default_factory=list)

    @property
    def has_anything_to_report(self) -> bool:
        return bool(
            self.signed_out
            or self.warning_message
            or self.follow_probe_failed_user
            or self.followed_accounts
            or self.saved_finds
        )


def render_report(data: SessionReportData) -> Optional[str]:
    """Render a short, warm, phone-friendly Markdown report for Marco.

    Returns None when nothing was saved/followed and there is no problem (per spec section 8).
    """
    if not data.has_anything_to_report:
        return None

    lines: List[str] = []
    mode_tag = " *(dry run)*" if data.dry_run else ""
    lines.append(f"# Instagram Update — {data.date_str}{mode_tag}")
    lines.append("")

    if data.signed_out:
        lines.append(
            f"**Action needed:** `@{data.account}` is signed out in the shared browser. "
            "Please sign back in (never paste passwords or codes in chat). "
            "The bot stopped and made no changes."
        )
        return "\n".join(lines) + "\n"

    if data.warning_message:
        lines.append(
            f"**Stopped for safety:** Instagram showed a warning, limit, or check: "
            f"`{data.warning_message}`. Future sessions are paused until you run `resume`."
        )
        lines.append("")

    if data.follow_probe_failed_user:
        lines.append(
            f"**Follow check:** Tried following [@{data.follow_probe_failed_user}]"
            f"(https://www.instagram.com/{data.follow_probe_failed_user}/), "
            "but it did not stay after reloading. Skipped further follows today to keep the account safe."
        )
        lines.append("")

    if data.saved_finds:
        lines.append("## Today's Finds")
        for item in data.saved_finds:
            author_part = (
                f"[@{item.author}](https://www.instagram.com/{item.author}/)"
                if item.author
                else "Unknown page"
            )
            liked_badge = " (saved & liked)" if item.liked else " (saved)"
            lines.append(f"- **[{item.title}]({item.url})**{liked_badge}")
            lines.append(f"  - Page / Maker: {author_part} | Topic: `{item.category}`")
            lines.append(f"  - On site: {item.site_relevance}")
        lines.append("")

    if data.followed_accounts:
        lines.append("## Accounts Followed")
        for user in data.followed_accounts:
            lines.append(f"- [@{user}](https://www.instagram.com/{user}/)")
        lines.append("")

    if data.queued_for_next_session:
        queued_str = ", ".join(f"@{u}" for u in data.queued_for_next_session[:8])
        lines.append(f"**Queued for next session:** {queued_str}")
        lines.append("")

    # Compact footer
    footer_parts = [
        f"Searches: {len(data.searches_run)}",
        f"Saved: {len(data.saved_finds)}",
        f"Liked: {data.liked_count}",
        f"Followed: {len(data.followed_accounts)}",
        f"Not interested: {data.not_interested_count}",
    ]
    lines.append("_" + " · ".join(footer_parts) + "_")
    return "\n".join(lines) + "\n"


def save_report(
    report_text: str,
    reports_dir: Path,
    tz_name: str = "Asia/Dubai",
    dry_run: bool = False,
) -> Path:
    """Write the Markdown report to reports/YYYY-MM-DD.md (or -dry-run.md)."""
    reports_dir.mkdir(parents=True, exist_ok=True)
    today = datetime.now(ZoneInfo(tz_name)).strftime("%Y-%m-%d")
    suffix = "-dry-run.md" if dry_run else ".md"
    path = reports_dir / f"{today}{suffix}"
    # If already exists today, append a timestamped section
    if path.exists():
        ts = datetime.now(ZoneInfo(tz_name)).strftime("%H:%M")
        with path.open("a", encoding="utf-8") as f:
            f.write(f"\n---\n_Run at {ts} ({tz_name})_\n\n")
            f.write(report_text)
    else:
        path.write_text(report_text, encoding="utf-8")
    return path
