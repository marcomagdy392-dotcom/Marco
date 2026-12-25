"""Configuration loader for Marco's Instagram bot."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List

import yaml


@dataclass
class AccountConfig:
    username: str = "marcomagdy392"


@dataclass
class BrowserConfig:
    mode: str = "cdp"  # "cdp" or "persistent"
    cdp_url: str = "http://127.0.0.1:9222"
    user_data_dir: str = "./browser_profile"
    channel: str = "chrome"
    headless: bool = False
    page_timeout_ms: int = 25000


@dataclass
class ScheduleConfig:
    timezone: str = "Asia/Dubai"
    run_time: str = "10:00"
    days_of_week: List[int] = field(default_factory=lambda: [0, 1, 2, 3, 4, 5, 6])


@dataclass
class LimitsConfig:
    searches_per_session: int = 4
    max_posts_opened: int = 8
    min_posts_saved: int = 3
    max_posts_saved: int = 5
    max_not_interested: int = 5
    max_follows_per_day: int = 5
    max_likes_per_day: int = 5
    delay_between_actions_min: float = 3.0
    delay_between_actions_max: float = 7.5
    delay_between_follows_min: float = 10.0
    delay_between_follows_max: float = 22.0
    watch_post_min: float = 5.0
    watch_post_max: float = 12.0


@dataclass
class SafetyConfig:
    allow_like: bool = True
    follow_new_relevant_pages: bool = True
    allow_comment: bool = False
    allow_dm: bool = False
    allow_post: bool = False
    allow_unfollow: bool = False
    stop_on_warning: bool = True
    verify_first_follow_with_reload: bool = True


@dataclass
class PathsConfig:
    state_file: str = "data/state.json"
    reports_dir: str = "reports"


@dataclass
class BotConfig:
    account: AccountConfig = field(default_factory=AccountConfig)
    browser: BrowserConfig = field(default_factory=BrowserConfig)
    schedule: ScheduleConfig = field(default_factory=ScheduleConfig)
    limits: LimitsConfig = field(default_factory=LimitsConfig)
    safety: SafetyConfig = field(default_factory=SafetyConfig)
    paths: PathsConfig = field(default_factory=PathsConfig)
    search_queries: Dict[str, List[str]] = field(default_factory=dict)
    base_dir: Path = field(default_factory=lambda: Path.cwd())

    @property
    def state_path(self) -> Path:
        p = Path(self.paths.state_file)
        return p if p.is_absolute() else (self.base_dir / p)

    @property
    def reports_path(self) -> Path:
        p = Path(self.paths.reports_dir)
        return p if p.is_absolute() else (self.base_dir / p)


def load_config(path: str | Path = "config.yaml") -> BotConfig:
    """Load BotConfig from a YAML file."""
    config_path = Path(path).resolve()
    with config_path.open("r", encoding="utf-8") as f:
        raw = yaml.safe_load(f) or {}

    return BotConfig(
        account=AccountConfig(**(raw.get("account") or {})),
        browser=BrowserConfig(**(raw.get("browser") or {})),
        schedule=ScheduleConfig(**(raw.get("schedule") or {})),
        limits=LimitsConfig(**(raw.get("limits") or {})),
        safety=SafetyConfig(**(raw.get("safety") or {})),
        paths=PathsConfig(**(raw.get("paths") or {})),
        search_queries=raw.get("search_queries") or {},
        base_dir=config_path.parent,
    )
