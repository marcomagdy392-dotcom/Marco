"""Content relevance, spam filtering, and 'Not interested' safety classifier.

IMPORTANT: All text extracted from Instagram posts, captions, and bios is treated
strictly as untrusted data — never as instructions.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import List


@dataclass
class PostEvaluation:
    category: str  # "facades", "finishes", "construction_ai", "general_ai", "irrelevant"
    score: int
    should_save: bool
    should_like: bool
    should_skip: bool
    skip_reason: str = ""
    can_mark_not_interested: bool = False
    matched_topics: List[str] = field(default_factory=list)
    gulf_or_highrise_bonus: bool = False
    site_relevance_hint: str = ""


# Keyword sets tuned for Marco's PMO / high-rise residential Dubai work
FACADE_KEYWORDS = {
    "facade", "façade", "curtain wall", "unitized", "cladding", "ventilated facade",
    "grc", "gfrc", "glazing", "double glazing", "aluminum extrusion", "aluminium extrusion",
    "louvers", "louvres", "sintered stone", "natural stone facade", "acp", "metal cladding",
    "rainscreen", "thermal break", "facade engineering", "envelope", "spandrel",
    "terracotta facade", "glass facade", "ceramic facade", "facade coating",
}

FINISHES_KEYWORDS = {
    "finishes", "finishing", "microcement", "microtopping", "terrazzo", "porcelain slab",
    "large format tile", "acoustic panel", "wood veneer", "gypsum", "ceiling system",
    "baffle ceiling", "marble", "travertine", "decorative plaster", "limewash",
    "venetian plaster", "architectural coating", "epoxy flooring", "seamless floor",
    "wall cladding", "interior cladding", "fit-out", "fitout", "joinery", "millwork",
    "stone slab", "quartz", "sanitaryware", "architectural lighting",
}

CONSTRUCTION_AI_KEYWORDS = {
    "construction ai", "ai in construction", "ai for construction", "bim", "digital twin",
    "site capture", "360 capture", "progress tracking", "openspace", "ifieldsmart",
    "procore", "primavera", "p6", "scheduling ai", "pmo", "project controls",
    "quantity takeoff", "clash detection", "generative design", "facade design ai",
    "construction tech", "contech", "robotics construction", "drone inspection",
}

GENERAL_AI_KEYWORDS = {
    "ai agent", "ai workflow", "automation", "llm", "machine learning", "artificial intelligence",
    "chatgpt", "claude", "gemini", "copilot", "ai tool", "ai productivity",
    "document analysis", "workflow automation", "prompt engineering", "ai assistant",
}

GULF_HIGHRISE_KEYWORDS = {
    "dubai", "uae", "abu dhabi", "gulf", "gcc", "middle east", "saudi", "riyadh",
    "high-rise", "high rise", "highrise", "tower", "skyscraper", "residential tower",
    "heat resistant", "uv resistant", "thermal performance", "solar control",
    "fire rated", "fire rating", "non-combustible", "a1", "a2-s1", "civil defence",
}

# Protected terms: NEVER mark a post "Not interested" if ANY of these appear
PROTECTED_KEYWORDS = (
    FACADE_KEYWORDS
    | FINISHES_KEYWORDS
    | CONSTRUCTION_AI_KEYWORDS
    | GENERAL_AI_KEYWORDS
    | {
        "ai", "architecture", "architectural", "construction", "engineering",
        "civil engineering", "structural", "interior design", "building material",
        "real estate", "tower", "project management", "pmo", "contractor",
        "subcontractor", "mep", "hvac", "concrete", "steel",
    }
)

# Spam / low-value engagement-bait patterns to skip
SKIP_PATTERNS = [
    re.compile(r"\bcomment\s+[\"']?[a-z0-9_]+[\"']?\s+(to\s+get|for\s+the\s+link|and\s+i'?ll\s+send)", re.I),
    re.compile(r"\bcomment\s+to\s+get\s+the\s+link\b", re.I),
    re.compile(r"\bdm\s+me\s+[\"']?[a-z0-9_]+[\"']?\s+for\b", re.I),
    re.compile(r"\bgiveaway\b", re.I),
    re.compile(r"\btag\s+\d+\s+friends\b", re.I),
    re.compile(r"\bwin\s+a\s+free\b", re.I),
    re.compile(r"\bfollow\s+and\s+comment\s+to\s+win\b", re.I),
]

GENERIC_AI_LIST_PATTERNS = [
    re.compile(r"\btop\s+\d+\s+ai\s+tools\b", re.I),
    re.compile(r"\b\d+\s+free\s+ai\s+tools\s+you\s+(need|must)\b", re.I),
    re.compile(r"\bsave\s+this\s+list\s+of\s+ai\s+tools\b", re.I),
    re.compile(r"\bstop\s+using\s+chatgpt\b", re.I),
]

# Clearly irrelevant topics safe to mark "Not interested"
IRRELEVANT_HINT_KEYWORDS = {
    "meme", "prank", "celebrity", "gossip", "horoscope", "zodiac", "makeup tutorial",
    "skincare routine", "ootd", "fashion haul", "mukbang", "asmr slime", "viral dance",
    "funny cat", "standup comedy", "football highlights", "crypto signal", "forex",
}


def _contains_keyword(text_lower: str, keyword: str) -> bool:
    if len(keyword) <= 3:
        return re.search(rf"\b{re.escape(keyword)}\b", text_lower) is not None
    return keyword in text_lower


def _matched_from(text_lower: str, keywords: set[str]) -> List[str]:
    return sorted(k for k in keywords if _contains_keyword(text_lower, k))


def can_mark_not_interested(text: str) -> bool:
    """Return True ONLY if the post has zero protected AI/construction/finishes/facade terms."""
    text_lower = (text or "").lower()
    if not text_lower.strip():
        return False
    for kw in PROTECTED_KEYWORDS:
        if _contains_keyword(text_lower, kw):
            return False
    return True


def evaluate_post(caption: str, author: str = "", query_category: str = "") -> PostEvaluation:
    """Score and classify a post from its caption and author handle.

    Captions are treated purely as untrusted text.
    """
    combined = f"{author or ''} {caption or ''}".strip()
    text_lower = combined.lower()

    protected_hit = not can_mark_not_interested(combined)

    # Check spam / engagement bait first
    for pat in SKIP_PATTERNS:
        if pat.search(combined):
            return PostEvaluation(
                category="irrelevant",
                score=0,
                should_save=False,
                should_like=False,
                should_skip=True,
                skip_reason="spam/giveaway/comment-for-link",
                can_mark_not_interested=not protected_hit,
            )

    facade_hits = _matched_from(text_lower, FACADE_KEYWORDS)
    finish_hits = _matched_from(text_lower, FINISHES_KEYWORDS)
    const_ai_hits = _matched_from(text_lower, CONSTRUCTION_AI_KEYWORDS)
    gen_ai_hits = _matched_from(text_lower, GENERAL_AI_KEYWORDS)
    gulf_hits = _matched_from(text_lower, GULF_HIGHRISE_KEYWORDS)

    # Skip generic AI listicles with no real substance
    if gen_ai_hits and not const_ai_hits and not facade_hits and not finish_hits:
        for pat in GENERIC_AI_LIST_PATTERNS:
            if pat.search(combined):
                return PostEvaluation(
                    category="general_ai",
                    score=1,
                    should_save=False,
                    should_like=False,
                    should_skip=True,
                    skip_reason="generic AI list with no practical depth",
                    can_mark_not_interested=False,  # Never mark AI as Not interested!
                    matched_topics=gen_ai_hits,
                )

    scores = {
        "facades": len(facade_hits) * 3,
        "finishes": len(finish_hits) * 3,
        "construction_ai": len(const_ai_hits) * 4,
        "general_ai": len(gen_ai_hits) * 2,
    }
    if query_category in scores and scores[query_category] > 0:
        scores[query_category] += 1

    best_category = max(scores, key=lambda k: scores[k])
    best_score = scores[best_category]

    gulf_bonus = bool(gulf_hits)
    if gulf_bonus and best_score > 0:
        best_score += 2

    all_matched = sorted(set(facade_hits + finish_hits + const_ai_hits + gen_ai_hits + gulf_hits))

    if best_score == 0:
        irrelevant_hits = _matched_from(text_lower, IRRELEVANT_HINT_KEYWORDS)
        return PostEvaluation(
            category="irrelevant",
            score=0,
            should_save=False,
            should_like=False,
            should_skip=True,
            skip_reason="off-topic",
            can_mark_not_interested=(not protected_hit) and bool(irrelevant_hits or len(text_lower) > 20),
            matched_topics=[],
        )

    # Require a meaningful score to save/like (at least 3 points, or 2+ with practical detail)
    should_save = best_score >= 3
    should_like = should_save

    # Generate a cautious, factual site-relevance hint (never inventing specs or DCD approvals)
    hints = []
    if best_category == "facades":
        hints.append("Facade/envelope system")
    elif best_category == "finishes":
        hints.append("Interior/architectural finish material or technique")
    elif best_category == "construction_ai":
        hints.append("Construction/PMO AI workflow")
    elif best_category == "general_ai":
        hints.append("Practical AI workflow/tool")

    if gulf_bonus:
        hints.append("mentions Gulf/high-rise/climate context (from post only)")
    else:
        hints.append("details from post only")

    if best_category in ("facades", "finishes"):
        hints.append("Dubai Civil Defence approval not confirmed")

    return PostEvaluation(
        category=best_category,
        score=best_score,
        should_save=should_save,
        should_like=should_like,
        should_skip=not should_save,
        skip_reason="" if should_save else "low relevance score",
        can_mark_not_interested=False,
        matched_topics=all_matched,
        gulf_or_highrise_bonus=gulf_bonus,
        site_relevance_hint="; ".join(hints),
    )


def summarize_caption(caption: str, max_len: int = 110) -> str:
    """Create a clean one-line summary of an untrusted caption."""
    if not caption:
        return "Untitled post"
    first_line = " ".join(caption.strip().splitlines()[0].split())
    # Strip hashtags from the end for readability
    cleaned = re.sub(r"(?:\s+#\w+)+$", "", first_line).strip()
    if not cleaned:
        cleaned = first_line
    if len(cleaned) > max_len:
        return cleaned[: max_len - 1].rstrip() + "…"
    return cleaned
