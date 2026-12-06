"""Asset catalogs in the nve.assets/1 format (ADR 054): bundled catalog, remote sources, fetch, shadowing, credits."""
import json
from pathlib import Path
import subprocess
import sys

import pytest

from nve import assetlib, assets, resources
from nve.paths import INSTALL_ROOT, NveError

WHOOSH = {"file": "sfx/v1/whoosh-air-1.m4a", "data": b"whoosh", "aliases": ["whoosh-short"],
          "roles": ["transition"], "intensity": 2, "tags": ["whoosh"]}
POP = {"file": "sfx/v1/pop-1.m4a", "data": b"pop", "roles": ["text-in"],
       "license": {"id": "CC-BY-4.0"}, "attribution": "Pop by Someone (CC BY 4.0)"}


def test_bundled_catalog_is_valid_and_up_to_date():
    data = json.loads((INSTALL_ROOT / "packs" / "catalog.json").read_text(encoding="utf-8"))
    assert assetlib.validate(data) == []
    script = INSTALL_ROOT / "build" / "bundled_catalog.py"
    if not script.exists():
        pytest.skip("build/ is not part of this edition")
    r = subprocess.run([sys.executable, str(script), "--check"],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_schema_refuses_what_adr_047_forbids():
    base = {"schema": "nve.assets/1", "source": "x", "version": 1}
    a = {"type": "sfx", "pack": "sfx/v1", "files": {"main": {"path": "sfx/v1/a.m4a", "sha256": "0" * 64}},
         "source": {"url": "u"}, "license": {"id": "CC0-1.0"}, "attribution": None}
    assert assetlib.validate({**base, "assets": {"sfx/a": a}}) == []
    bad_licence = {**a, "license": {"id": "Pixabay"}}
    assert assetlib.validate({**base, "assets": {"sfx/a": bad_licence}})
    no_credit = {**a, "license": {"id": "CC-BY-4.0"}}
    assert assetlib.validate({**base, "assets": {"sfx/a": no_credit}})
    font_not_vi = {**a, "type": "font", "family": "X", "vietnamese": False}
    assert assetlib.validate({**base, "assets": {"font/X": font_not_vi}})
    escape = {**a, "files": {"main": {"path": "../a.m4a", "sha256": "0" * 64}}}
    assert assetlib.validate({**base, "assets": {"sfx/a": escape}})


def test_bundled_packs_resolve_through_the_catalog(asset_repo):
    asset_repo({})
    assert assetlib.font_dir("Be Vietnam Pro") == INSTALL_ROOT / "packs" / "fonts" / "BeVietnamPro"
    assert assetlib.font_file("Montserrat").name == "Montserrat-Black.ttf"
    assert assets.resolve("lib:bgm/carefree") == INSTALL_ROOT / "packs" / "bgm" / "carefree.m4a"
    assert assets.emoji("1f525", None) == INSTALL_ROOT / "packs" / "emoji-noto" / "1f525.json"
    assert {"carefree", "inspired"} <= set(assets.list_assets("bgm", None))
    t = next(x for x in assets.bgm_catalog(None) if x["ref"] == "lib:bgm/carefree")
    assert t["credit_required"] and "vui tươi" in t["mood"]
    for t in assets.bgm_catalog(None):   # every bundled track carries what the planner picks music by
        assert t["bpm"] and t["energy"] in (1, 2, 3) and t["duration"] > 30, t["ref"]


def test_emoji_list_has_name_and_category_and_filters(asset_repo):
    asset_repo({"assets-free": {"assets": {"emoji/1f354": {
        "file": "emoji/v1/1f354.json", "data": b"{}", "codepoint": "1f354", "format": "lottie",
        "name": "hamburger", "category": "food-drink", "tags": ["noto", "hamburger"]}}}})
    everything = assets.emoji_catalog(None)
    assert len(everything) >= 25 and all(x["name"] and x["category"] for x in everything)
    food = assets.emoji_catalog(None, "food-drink")
    assert {"1f354", "1f9cb"} <= {x["codepoint"] for x in food}
    assert {x["category"] for x in food} == {"food-drink"}
    burger = next(x for x in food if x["codepoint"] == "1f354")
    assert burger["tags"] == ["hamburger"] and burger["credit_required"] is False   # fixture licence is CC0
    assert assets.list_assets("emoji", None, detail=True) == everything


def test_schema_knows_emoji_categories():
    base = {"schema": "nve.assets/1", "source": "x", "version": 1}
    e = {"type": "emoji", "pack": "emoji/v1", "files": {"main": {"path": "emoji/v1/1f354.json", "sha256": "0" * 64}},
         "codepoint": "1f354", "source": {"url": "u"}, "license": {"id": "CC0-1.0"}, "attribution": None}
    assert assetlib.validate({**base, "assets": {"emoji/1f354": {**e, "category": "food-drink"}}}) == []
    assert assetlib.validate({**base, "assets": {"emoji/1f354": {**e, "category": "snacks"}}})


def test_remote_catalog_listed_without_files_then_pack_fetched_on_first_use(asset_repo):
    asset_repo({"assets-free": {"assets": {"sfx/whoosh-air-1": WHOOSH, "sfx/pop-1": POP}}})
    assert {"whoosh-air-1", "whoosh-short", "pop-1"} <= set(assets.list_assets("sfx", None))
    root = resources.assets_files_root("assets-free")
    assert not (root / "sfx" / "v1").exists()                 # listing read the catalog only
    p = assets.resolve("lib:sfx/whoosh-short")                # alias -> canonical id
    assert p == root / "sfx/v1/whoosh-air-1.m4a" and p.read_bytes() == b"whoosh"
    assert (root / "sfx/v1/pop-1.m4a").exists()               # the whole pack came at once
    assert not (root / "other").exists()                       # only the pack folder
    assert [a["id"] for a in assetlib.find("sfx", roles=["transition"])] == ["sfx/whoosh-air-1"]
    assert assetlib.credits([p, root / "sfx/v1/pop-1.m4a", p]) == ["Pop by Someone (CC BY 4.0)"]


def test_big_pack_is_fetched_one_asset_at_a_time(asset_repo, monkeypatch):
    asset_repo({"assets-free": {"assets": {"sfx/whoosh-air-1": WHOOSH, "sfx/pop-1": POP}}})
    monkeypatch.setattr(resources, "WHOLE_PACK_MAX", -1)      # every pack counts as big
    root = resources.assets_files_root("assets-free")
    p = assets.resolve("lib:sfx/pop-1")
    assert p == root / "sfx/v1/pop-1.m4a" and p.exists()
    assert not (root / "sfx/v1/whoosh-air-1.m4a").exists()    # the rest of the pack stayed remote
    assert not (root / "sfx/v1/.verified").exists()
    assert assets.resolve("lib:sfx/whoosh-short").read_bytes() == b"whoosh"
    assetlib.reset()
    monkeypatch.setattr(resources, "_clone", lambda *a: (_ for _ in ()).throw(RuntimeError("offline")))
    assert assets.resolve("lib:sfx/pop-1") == p                # cached files need no network


def test_cached_catalog_and_pack_need_no_network(asset_repo, monkeypatch):
    asset_repo({"assets-free": {"assets": {"sfx/pop-1": POP}}})
    first = assets.resolve("lib:sfx/pop-1")
    assetlib.reset()
    monkeypatch.setattr(resources, "_clone", lambda *a: (_ for _ in ()).throw(RuntimeError("offline")))
    assert assets.resolve("lib:sfx/pop-1") == first


def test_earlier_source_shadows_later_one(asset_repo, as_pro):
    asset_repo({"assets-pro": {"edition": "pro_assets", "assets": {"sfx/pop-1": {**POP, "data": b"pro"}}},
                "assets-free": {"assets": {"sfx/pop-1": POP}}})
    assert assets.resolve("lib:sfx/pop-1").read_bytes() == b"pro"
    assert [a["library"] for a in assetlib.find("sfx")] == ["assets-pro"]


def test_unreachable_source_is_skipped_and_bundled_still_works(asset_repo, monkeypatch):
    asset_repo({"assets-free": {"assets": {"sfx/pop-1": POP}}})
    monkeypatch.setenv("NVE_ASSETS_FREE_URL", "file:///nonexistent/repo")
    assert "pop-1" not in assets.list_assets("sfx", None)
    assert assets.resolve("lib:bgm/carefree").exists()


def test_tampered_catalog_or_file_is_refused(asset_repo, monkeypatch):
    repos = asset_repo({"assets-free": {"assets": {"sfx/pop-1": POP}}})
    repo = repos["assets-free"]
    (repo / "assets/sfx/v1/pop-1.m4a").write_bytes(b"evil")
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qam", "x"],
                   check=True)
    with pytest.raises(NveError, match="checksum"):
        assets.resolve("lib:sfx/pop-1")
    rj = json.loads(resources.CATALOG.read_text())
    rj["assets-free"]["sha256"] = "0" * 64
    resources.CATALOG.write_text(json.dumps(rj))
    assetlib.reset()
    monkeypatch.setattr(resources, "_FAILED", {})
    assert "pop-1" not in assets.list_assets("sfx", None)


def test_compose_credits_come_from_the_catalog(asset_repo):
    from nve import compose_plan
    asset_repo({"assets-free": {"assets": {"sfx/pop-1": POP}}})
    sfx = assets.resolve("lib:sfx/pop-1")
    bgm = assets.resolve("lib:bgm/inspired")
    lines = compose_plan.credits({"bgm": {"path": str(bgm)}, "sfx": [{"path": str(sfx)}], "stamps": []})
    assert lines[0].startswith('Music: "Inspired" Kevin MacLeod') and lines[1] == "Pop by Someone (CC BY 4.0)"


def test_shipped_resources_pin_every_asset_source():
    """Each asset source in resources.json pins its catalog; the Pro one is edition-gated."""
    for rid, e in resources.asset_sources().items():
        assert e["repo"].startswith("https://github.com/nhathm/") and len(e["sha256"]) == 64
        if "pro" in rid:
            assert e.get("edition") == "pro_assets"


@pytest.fixture
def as_pro(tmp_path, monkeypatch):
    from nve import edition
    f = tmp_path / "EDITION.json"
    f.write_text('{"tier": "pro"}')
    monkeypatch.setattr(edition, "EDITION_FILE", f)
    edition.current.cache_clear()
    assetlib.reset()
    yield
    edition.current.cache_clear()


def _sfx(name, concept, intensity=1, duration=0.2, attack_ms=10.0, roles=("text-in",), **kw):
    return {"file": f"sfx/v1/{name}.m4a", "data": name.encode(), "concept": concept, "intensity": intensity,
            "duration": duration, "attack_ms": attack_ms, "roles": list(roles), **kw}


def test_pick_sfx_by_role_concept_intensity_and_length(asset_repo):
    asset_repo({"assets-free": {"assets": {
        "sfx/pop-a": _sfx("pop-a", "pop"), "sfx/pop-b": _sfx("pop-b", "pop"), "sfx/pop-c": _sfx("pop-c", "pop"),
        "sfx/typing-long": _sfx("typing-long", "typing", duration=9.4),
        "sfx/boom-1": _sfx("boom-1", "boom", 3, 2.5, 120, ("impact",)),
        "sfx/boom-drop": _sfx("boom-drop", "boom", 3, 2.8, 1010, ("impact",)),
        "sfx/thud": _sfx("thud", "impact", 1, 0.2, 5, ("impact",))}}})
    ids = lambda cue, **kw: [a["id"] for a in assetlib.sfx_candidates(cue, **kw)]   # noqa: E731
    assert ids({"cue": "text-in", "concept": "pop"}) == ["sfx/pop-a", "sfx/pop-b", "sfx/pop-c"]
    assert "sfx/typing-long" not in ids({"cue": "text-in", "max_len": 0.3})
    assert ids({"cue": "text-in", "concept": "no-such"}) == ids({"cue": "text-in"})   # a filter never empties
    assert ids({"cue": "impact", "intensity": 3}) == ["sfx/boom-1", "sfx/boom-drop"]
    assert ids({"cue": "impact", "intensity": 2}) == ["sfx/boom-1", "sfx/boom-drop", "sfx/thud"]   # ties kept
    assert ids({"cue": "impact", "concept": "boom", "max": 0.7}) == ["sfx/boom-1"]     # hit must be played
    assert ids({"cue": "text-in", "concept": "pop"}, banned={"pop"}) == ["sfx/typing-long"]   # ban by concept
    assert ids({"cue": "text-in"}, banned={"*"}) == [] and ids({"cue": "money"}) == []
    picks = [assetlib.pick_sfx({"cue": "text-in", "concept": "pop"}, "proj", n)["id"] for n in range(4)]
    assert len(set(picks[:3])) == 3 and picks[3] == picks[0]                          # rotates on repeats
    assert picks == [assetlib.pick_sfx({"cue": "text-in", "concept": "pop"}, "proj", n)["id"] for n in range(4)]


def test_cue_hit_lands_on_at_in_the_plan(asset_repo, tmp_path):
    from nve import compose_plan
    asset_repo({"assets-free": {"assets": {"sfx/boom-1": _sfx("boom-1", "boom", 3, 2.5, 120, ("impact",))}}})
    sb = {"project": "p", "output": {"width": 1080, "height": 1920, "fps": 30}, "style": {}, "sources": [],
          "tracks": {"video": [], "overlay": [],
                     "audio": [{"kind": "sfx", "cue": "impact", "concept": "boom", "at": 2.0, "volume": 0.3}]}}
    plan = compose_plan.build(sb, [], tmp_path / "cut.mp4", 5.0, tmp_path, None)
    assert [(Path(x["path"]).stem, x["at"]) for x in plan["sfx"]] == [("boom-1", 1.88)]


def test_pick_sfx_prefers_the_pro_library(asset_repo, as_pro):
    asset_repo({"assets-pro": {"edition": "pro_assets", "assets": {"sfx/pop-pro": _sfx("pop-pro", "pop")}},
                "assets-free": {"assets": {"sfx/pop-a": _sfx("pop-a", "pop"), "sfx/boom-1": _sfx(
                    "boom-1", "boom", 3, 2.5, 120, ("impact",))}}})
    assert [a["id"] for a in assetlib.sfx_candidates({"cue": "text-in", "concept": "pop"})] == ["sfx/pop-pro"]
    assert [a["id"] for a in assetlib.sfx_candidates({"cue": "impact"})] == ["sfx/boom-1"]   # Pro has none: public
    assert [a["id"] for a in assetlib.sfx_candidates({"cue": "text-in"}, banned={"pop-pro"})] == ["sfx/pop-a"]


def test_sfx_catalog_entries_share_one_set_of_fields(tmp_path):
    # a workspace sound that is in no catalog used to come back without concept/duration/intensity (KeyError in scripts)
    (tmp_path / "library" / "sfx").mkdir(parents=True)
    (tmp_path / "library" / "sfx" / "my-boing.wav").write_bytes(b"")
    entries = assets.sfx_catalog(tmp_path)
    loose = next(e for e in entries if e["ref"] == "lib:sfx/my-boing")
    assert loose["concept"] is None and loose["duration"] is None and loose["intensity"] is None
    assert len({tuple(sorted(e)) for e in entries}) == 1
