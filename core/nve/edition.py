"""Which edition this install is (ADR 046). This is the only module that reads the tier.

Every install carries <install>/EDITION.json: the Pro repo commits {"edition": "pro", "tier": "pro"}, the public
exports and the cloud zips write their own. Three editions (ADR 059): Pro (private), Premium (public, the Pro
feature set) and Standard (public, no pro/). A missing or unreadable file means Standard (fail-closed), so a copy
that lost the file never unlocks Pro content.

Code asks `edition.has("<feature>")`, never compares tiers or probes the pro/ folder itself.
"""
from __future__ import annotations

import json
from functools import lru_cache

from nve.paths import INSTALL_ROOT

EDITION_FILE = INSTALL_ROOT / "EDITION.json"
TIERS = ("pro", "premium", "standard")
FALLBACK = {"edition": "standard", "tier": "standard"}
PRO_TIERS = ("pro", "premium")   # tiers that ship pro/ and have every Pro feature

# feature -> tiers that have it. A new edition-gated feature is one line here.
FEATURES: dict[str, tuple[str, ...]] = {
    "pro_assets": PRO_TIERS,     # the Pro asset library (resources.json "assets-pro", ADR 054)
    "pro_items": PRO_TIERS,      # pro:<name> templates and blocks
    "pro_commands": PRO_TIERS,   # nve ref / style / voice (code in pro/python/nve_pro)
    "ai_key": ("pro",),          # key engines ibk / matanyone2 / vision / hfmatte (MatAnyone 2 is non-commercial)
    "scene_fx": PRO_TIERS,       # moving-scene backgrounds and person layer effects (bob, sway, …, preset float)
}


@lru_cache(maxsize=1)
def current() -> dict:
    """{"edition": ..., "tier": ...} from EDITION.json; Standard when it is missing, unreadable or unknown."""
    try:
        data = json.loads(EDITION_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return dict(FALLBACK)
    if not isinstance(data, dict) or data.get("tier") not in TIERS:
        return dict(FALLBACK)
    return {**data, "edition": data.get("edition") or data["tier"]}


def tier() -> str:
    return current()["tier"]


def has(feature: str) -> bool:
    if feature not in FEATURES:
        raise KeyError(f"unknown edition feature '{feature}'")
    return tier() in FEATURES[feature]
