"""Which edition this install is (ADR 046). This is the only module that reads the tier.

Every install carries <install>/EDITION.json: the Pro repo commits {"edition": "pro", "tier": "pro"}, the public
exports and the cloud zips write their own. A missing or unreadable file means Free (fail-closed), so a copy
that lost the file never unlocks Pro content. Standard and Free have the same features for now (ADR 043).

Code asks `edition.has("<feature>")`, never compares tiers or probes the pro/ folder itself.
"""
from __future__ import annotations

import json
from functools import lru_cache

from nve.paths import INSTALL_ROOT

EDITION_FILE = INSTALL_ROOT / "EDITION.json"
TIERS = ("pro", "standard", "free")
FALLBACK = {"edition": "free", "tier": "free"}

# feature -> tiers that have it. A new edition-gated feature is one line here.
FEATURES: dict[str, tuple[str, ...]] = {
    "pro_assets": ("pro",),     # the Pro asset library (resources.json "assets-pro", ADR 054)
    "pro_items": ("pro",),      # pro:<name> templates and blocks
    "pro_commands": ("pro",),   # nve ref / style / voice (code in pro/python/nve_pro)
}


@lru_cache(maxsize=1)
def current() -> dict:
    """{"edition": ..., "tier": ...} from EDITION.json; Free when it is missing, unreadable or unknown."""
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
