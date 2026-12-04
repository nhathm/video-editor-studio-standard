"""The capability router (nve.engines.run_capability): preference chain, pins, every fallback path,
error codes, crash counting and the socket contracts (ADR 048)."""
import json
import re
from pathlib import Path

import pytest

from nve import engines as E
from nve.engines import contracts as C
from nve.paths import NveError


def _engine(eid, *, available=True, why="", raises=None, result=None, calls=None, capability="demo"):
    class Eng(E.Engine):
        id = eid

        def available(self, ctx):
            return available, why

        def run(self, job, ctx):
            if calls is not None:
                calls.append(eid)
            if raises:
                raise raises
            return dict(result or {"by": eid})
    Eng.capability = capability
    return Eng


@pytest.fixture
def router(monkeypatch, tmp_path):
    """Install fake engines for capability 'demo' and a default chain a -> b -> c."""
    def setup(*engs, chain=("a", "b", "c")):
        monkeypatch.setattr(E, "_registry", lambda: {f"{e.capability}.{e.id}": e for e in engs})
        root = tmp_path / "install"
        root.mkdir(exist_ok=True)
        (root / "engines.json").write_text(json.dumps({"chains": {c: list(chain) for c in ("demo", "cut", "compose")}}))
        monkeypatch.setattr(E, "INSTALL_ROOT", root)
        return E.Ctx(env={}, workspace=None)
    return setup


def test_first_available_engine_wins_without_notes(router):
    calls = []
    ctx = router(_engine("a", calls=calls), _engine("b", calls=calls))
    res = E.run_capability("demo", {}, ctx)
    assert res == {"by": "a", "engine": "a"} and calls == ["a"] and ctx.notes == []


def test_unavailable_and_missing_engines_are_skipped_with_a_note(router):
    ctx = router(_engine("a", available=False, why="no node"), _engine("c"))   # b is not installed
    res = E.run_capability("demo", {}, ctx)
    assert res["engine"] == "c"
    assert ctx.notes == ["demo: used c (skipped a [unavailable]: no node; b [not_installed]: not installed)"]


def test_an_unavailable_reason_can_carry_a_code(router):
    ctx = router(_engine("a", available=False, why=E.EngineError("no_key", "no API key")), _engine("b"))
    assert E.run_capability("demo", {}, ctx)["engine"] == "b"
    assert ctx.notes == ["demo: used b (skipped a [no_key]: no API key)"]


@pytest.mark.parametrize("err", [E.EngineError("failed", "boom"), E.EngineError("no_network", "gone"), NveError("bad input")])
def test_known_failures_fall_back(router, err):
    calls = []
    ctx = router(_engine("a", raises=err, calls=calls), _engine("b", calls=calls))
    res = E.run_capability("demo", {}, ctx)
    assert res["engine"] == "b" and calls == ["a", "b"]
    assert re.match(r"demo: used b \(skipped a \[(failed|no_network)\]: ", ctx.notes[0])


def test_an_adapter_crash_still_falls_back_and_is_counted(router, tmp_path):
    ctx = router(_engine("a", raises=ZeroDivisionError("oops")), _engine("b"))
    ctx.workspace = tmp_path / "ws"
    for _ in range(2):
        assert E.run_capability("demo", {}, ctx)["engine"] == "b"
    assert "a [crashed]: ZeroDivisionError: oops" in ctx.notes[0]
    seen = E.crashes(ctx.workspace)
    assert seen["demo.a"]["count"] == 2 and "oops" in seen["demo.a"]["error"]
    from nve.env import format_report
    d = {"nve_version": "x", "runtime": "local", "edition": {"tier": "standard"}, "level": "L0", "node": None,
         "opencv": False, "tools": {"ffmpeg": "7", "libass": True}, "keys": {"elevenlabs": False, "heygen": None},
         "engine_crashes": seen}
    assert "demo.a crashed 2x" in format_report(d)


def test_all_engines_fail_lists_every_reason(router):
    ctx = router(_engine("a", available=False, why=E.EngineError("no_key", "no key")),
                 _engine("b", raises=E.EngineError("failed", "timeout")), _engine("c", raises=RuntimeError("bug")))
    with pytest.raises(E.NoEngine) as e:
        E.run_capability("demo", {}, ctx)
    msg = str(e.value)
    assert "No engine could do 'demo'" in msg
    assert "a [no_key]: no key" in msg and "b [failed]: timeout" in msg and "c [crashed]: RuntimeError: bug" in msg
    assert "For the user: a: " + E.CODES["no_key"] in msg
    assert [a["code"] for a in e.value.attempts] == ["no_key", "failed", "crashed"]
    assert isinstance(e.value, NveError)   # callers that catch NveError keep working


def test_pins_move_an_engine_first_storyboard_over_studio(router, tmp_path):
    ctx = router(_engine("a"), _engine("b"), _engine("c"))
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "studio.json").write_text(json.dumps({"engines": {"demo": "b"}}))
    ctx.workspace = ws
    assert E.chain("demo", ctx) == ["b", "a", "c"]
    ctx.storyboard = {"engines": {"demo": "c"}}
    assert E.chain("demo", ctx) == ["c", "a", "b"]
    assert E.run_capability("demo", {}, ctx)["engine"] == "c"


def test_only_runs_exactly_that_engine(router):
    ctx = router(_engine("a"), _engine("b", raises=E.EngineError("failed", "no")))
    with pytest.raises(NveError, match=r"b \[failed\]: no"):
        E.run_capability("demo", {}, ctx, only="b")


def test_shipped_chains_name_registered_engines():
    """Every engine named in engines.json exists (a typo would silently skip it)."""
    from nve.paths import INSTALL_ROOT
    reg = E._registry()
    for cap, ids in json.loads((INSTALL_ROOT / "engines.json").read_text())["chains"].items():
        for eid in ids:
            assert f"{cap}.{eid}" in reg, f"{cap}.{eid}"


def test_engine_error_codes_are_a_closed_set():
    with pytest.raises(ValueError):
        E.EngineError("oops")
    e = E.EngineError("no_network", "huggingface.co blocked")
    assert e.code == "no_network" and e.user_hint == E.CODES["no_network"] and str(e) == "huggingface.co blocked"


ENGINE_SRC = Path(E.__file__).parent


def test_every_adapter_raises_known_codes():
    codes = set()
    for f in ENGINE_SRC.glob("*.py"):
        codes |= set(re.findall(r'EngineError\(\s*"([a-z_]+)"', f.read_text()))
    assert codes and codes <= set(E.CODES), codes - set(E.CODES)
    assert not re.search(r"EngineFailed|EngineUnavailable", "".join(f.read_text() for f in ENGINE_SRC.glob("*.py")))


def test_adapters_only_read_job_keys_the_contract_declares():
    """A job key an adapter reads but the contract does not list = the contract drifted."""
    by_cap = {}
    for eng in E._registry().values():
        src = Path(__import__(eng.__module__, fromlist=["x"]).__file__).read_text()
        by_cap.setdefault(eng.capability, set()).update(re.findall(r'job(?:\["|\.get\(")([a-z_]+)"', src))
    assert set(by_cap) == set(C.CONTRACTS)
    for cap, keys in by_cap.items():
        declared = set(C.CONTRACTS[cap][0].__annotations__) | set().union(
            *(getattr(b, "__annotations__", {}).keys() for b in C.CONTRACTS[cap][0].__mro__))
        assert keys <= declared, (cap, keys - declared)


def test_contract_checks_are_on_in_tests():
    assert C.enabled()


def test_a_bad_job_is_a_bug_not_a_fallback(router):
    calls = []
    ctx = router(_engine("a", capability="cut", calls=calls), _engine("b", capability="cut", calls=calls))
    with pytest.raises(C.ContractError, match="missing 'segments'"):
        E.run_capability("cut", {"width": 10, "height": 10, "fps": 30, "work": "w", "out": "o"}, ctx)
    assert calls == []


def test_a_bad_result_is_reported_with_the_engine(router):
    ctx = router(_engine("a", capability="compose", result={"by": "a"}))
    with pytest.raises(C.ContractError, match="compose result from a .*needs 'out' or 'stills'"):
        E.run_capability("compose", {"plan": {}, "work": "w", "out": "o.mp4"}, ctx)


def test_contract_checks_off_cost_nothing(router, monkeypatch):
    monkeypatch.setenv("NVE_CHECK_CONTRACTS", "0")
    ctx = router(_engine("a", capability="compose", result={"by": "a"}))
    assert E.run_capability("compose", {"oops": 1}, ctx)["engine"] == "a"


@pytest.mark.parametrize("data,errs", [
    ({"src": "a", "out": "b", "work": "c"}, []),
    ({"src": "a", "out": "b", "work": "c", "language": None}, []),
    ({"src": "a", "out": "b", "work": "c", "language": 3}, ["'language' should be"]),
    ({"src": "a", "out": "b"}, ["missing 'work'"]),
    ([], ["expected a dict"]),
])
def test_contract_problems(data, errs):
    got = C.problems(C.TranscribeJob, data)
    assert len(got) == len(errs) and all(g.startswith(e) for g, e in zip(got, errs))


def test_int_is_not_bool():
    job = {"segments": [], "width": True, "height": 10, "fps": 30, "work": "w", "out": "o"}
    assert C.problems(C.CutJob, job) == ["'width' should be int, got bool"]
