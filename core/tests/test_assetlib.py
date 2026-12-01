"""Asset catalogs in the nve.assets/1 format (ADR 054): bundled catalog, remote sources, fetch, shadowing, credits."""
import json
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
