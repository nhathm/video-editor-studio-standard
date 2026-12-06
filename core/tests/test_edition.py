"""nve.edition is the only source of the tier (ADR 046): fail-closed, and every gate asks it."""
import importlib.util
import json
from pathlib import Path

import pytest

from nve import assetlib, assets, edition, pro, registry
from nve.paths import INSTALL_ROOT, PRO_ROOT, NveError


@pytest.fixture
def as_edition(tmp_path, monkeypatch):
    """Run as the given edition: content is a dict written to EDITION.json, a raw string, or None (no file)."""
    def use(content):
        f = tmp_path / "EDITION.json"
        if content is not None:
            f.write_text(content if isinstance(content, str) else json.dumps(content), encoding="utf-8")
        monkeypatch.setattr(edition, "EDITION_FILE", f)
        edition.current.cache_clear()
    yield use
    edition.current.cache_clear()


@pytest.mark.parametrize("content", [None, "{not json", "[]", {"tier": "free"}, {"edition": "x"}])
def test_missing_or_bad_file_is_standard(as_edition, content):
    as_edition(content)
    assert edition.current() == {"edition": "standard", "tier": "standard"}
    assert not any(edition.has(f) for f in edition.FEATURES)


def test_standard_has_no_pro_features(as_edition):
    as_edition({"edition": "standard", "tier": "standard"})
    assert edition.tier() == "standard"
    assert not any(edition.has(f) for f in edition.FEATURES)


PRO_ONLY = {"ai_key"}   # features the owner keeps out of Premium (licence or choice)


@pytest.mark.parametrize("tier", ["pro", "premium"])
def test_pro_and_premium_have_every_pro_feature(as_edition, tier):
    as_edition({"tier": tier})
    assert edition.current()["edition"] == tier
    assert all(edition.has(f) for f in edition.FEATURES if tier == "pro" or f not in PRO_ONLY)


def test_ai_key_is_pro_only(as_edition):
    """MatAnyone 2 is non-commercial: the AI key engines never reach a public edition."""
    as_edition({"tier": "premium"})
    assert not edition.has("ai_key")
    as_edition({"tier": "pro"})
    assert edition.has("ai_key")


def test_unknown_feature_is_an_error(as_edition):
    as_edition({"tier": "pro"})
    with pytest.raises(KeyError):
        edition.has("pro-assets")


def test_install_carries_an_edition_file():
    """The Pro repo commits EDITION.json; public exports and cloud zips write their own."""
    data = json.loads((INSTALL_ROOT / "EDITION.json").read_text(encoding="utf-8"))
    assert data["tier"] in edition.TIERS


@pytest.mark.skipif(not (PRO_ROOT / "python" / "nve_pro").is_dir(), reason="only the Pro repo ships pro/")
def test_pro_folder_alone_never_unlocks_pro(as_edition, asset_repo, tmp_path):
    """Even with pro/ on disk, a Standard edition file hides Pro commands, templates/blocks and the Pro asset library."""
    asset_repo({"assets-pro": {"edition": "pro_assets", "assets": {
        "sfx/zz-pro-sfx": {"file": "sfx/v1/zz-pro-sfx.m4a", "data": b"pro-sfx"},
        "bgm/zz-pro-bgm": {"file": "bgm/v1/zz-pro-bgm.m4a", "data": b"pro-bgm", "title": "zz-pro-bgm"}}}})

    as_edition({"tier": "standard"})
    assetlib.reset()
    assert not pro.available()
    assert "pro" not in [ns for ns, _ in registry._roots("template", tmp_path)]
    assert "zz-pro-sfx" not in assets.list_assets("sfx", None)
    assert all(t["title"] != "zz-pro-bgm" for t in assets.bgm_catalog(None))
    with pytest.raises(NveError):
        assets.resolve("lib:sfx/zz-pro-sfx")

    as_edition({"tier": "pro"})
    assetlib.reset()
    assert pro.available()
    assert "pro" in [ns for ns, _ in registry._roots("template", tmp_path)]
    assert "zz-pro-sfx" in assets.list_assets("sfx", None)
    assert any(t["title"] == "zz-pro-bgm" for t in assets.bgm_catalog(None))
    assert assets.resolve("lib:sfx/zz-pro-sfx").read_bytes() == b"pro-sfx"


# ---- build scripts read editions/*.json and keep no list of their own ----

def _editions() -> dict:
    return {f.stem: json.loads(f.read_text(encoding="utf-8")) for f in (INSTALL_ROOT / "editions").glob("*.json")}


def _load(name: str):
    path = INSTALL_ROOT / "build" / f"{name}.py"
    if not path.exists():
        pytest.skip(f"build/{name}.py is not part of this edition")
    spec = importlib.util.spec_from_file_location(f"build_{name}", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_edition_files_are_valid():
    eds = _editions()
    assert eds, "no editions/*.json"
    for name, e in eds.items():
        assert e["tier"] in edition.TIERS and e["runtime"] in ("cloud", "local"), name
        assert name == f"{e['runtime']}-{e['tier']}", name
        for item in e["include"]:
            assert (INSTALL_ROOT / item).exists(), f"{name} includes missing {item}"
        if e["tier"] not in edition.PRO_TIERS:
            assert not any(i == "pro" or i.startswith("pro/") for i in e["include"]), name


def test_pack_exclude_patterns():
    pack = _load("pack")
    ex = ["core/tests", "**/__pycache__", "hooks"]
    assert pack.excluded("core/tests", ex) and pack.excluded("core/tests/test_core.py", ex)
    assert pack.excluded("core/nve/engines/__pycache__", ex)
    assert pack.excluded("hooks", ex)
    assert not pack.excluded("core/nve/engines/key.py", ex)
    assert not pack.excluded("core/testsuite.py", ex)


def test_export_drops_what_only_pro_includes():
    exp = _load("export_public")
    eds = _editions()
    if not any(e["tier"] == "pro" for e in eds.values()):
        pytest.skip("no Pro edition files here")
    pro_files = sorted(f"editions/{n}.json" for n, e in eds.items() if e["tier"] == "pro")
    for pub in exp.EDITIONS:
        if exp.ships_pro(pub):
            continue   # Premium ships the Pro tree: export_tree drops nothing for it (ADR 058)
        drop = exp.edition_drop(pub, INSTALL_ROOT)
        assert "pro" in drop
        assert sorted(d for d in drop if d.startswith("editions/")) == pro_files
        kept = {i for e in eds.values() if e["tier"] == pub for i in e["include"]}
        assert not kept & set(drop), pub


def test_public_bundles_drop_edition_gated_resources(tmp_path):
    """The Pro asset library entry never reaches a public resources.json (ADR 054)."""
    pack = _load("pack")
    f = tmp_path / "resources.json"
    data = {"whisper-small": {"version": "v1"}, "assets-free": {"kind": "assets"},
            "assets-pro": {"kind": "assets", "edition": "pro_assets"}}
    f.write_text(json.dumps(data))
    assert pack.strip_gated_resources(f, "pro") == [] and json.loads(f.read_text()) == data
    assert pack.strip_gated_resources(f, "premium") == []
    assert pack.strip_gated_resources(f, "standard") == ["assets-pro"]
    assert set(json.loads(f.read_text())) == {"whisper-small", "assets-free"}
