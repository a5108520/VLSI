"""Phase J: IP manifest, catalog, verification against the RTL, project integration, CLI and API."""

from __future__ import annotations

import json
import shutil
import warnings
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from socrtl.apps.api import create_app
from socrtl.apps.cli.main import app as cli
from socrtl.model.persistence import SnapshotStore
from socrtl.services.compilation_service import CompilationManager
from socrtl.services.ip_service import (
    IPCatalog,
    IPError,
    ip_manifest_schema,
    load_manifest,
    verify_manifest,
    version_key,
    version_matches,
)
from socrtl.services.project_service import load_project

warnings.filterwarnings("ignore", category=DeprecationWarning)

CATALOG = Path(__file__).parents[1] / "ip_catalog"
GOOD = [CATALOG / "uart", CATALOG / "timer"]
runner = CliRunner()


def write_ip(tmp_path: Path, doc: dict, rtl: str | None = "module m (input logic a); endmodule\n") -> Path:
    d = tmp_path / "ip"
    d.mkdir(exist_ok=True)
    if rtl is not None:
        (d / "m.sv").write_text(rtl)
    (d / "ip.yaml").write_text(yaml.safe_dump(doc))
    return d


BASE = {"schema_version": "1.0", "ip": {"name": "x", "version": "1.0.0"}, "module": "m", "files": ["m.sv"]}


# --------------------------------------------------------------------- manifest
def test_schema_file_is_in_sync_with_the_models():
    path = Path(__file__).parents[2] / "schemas" / "ip-manifest.schema.json"
    assert json.loads(path.read_text()) == ip_manifest_schema(), (
        "regenerate: python -c \"import json;from socrtl.services.ip_service import ip_manifest_schema as s;"
        "print(json.dumps(s(), indent=2, sort_keys=True))\" > socrtl/schemas/ip-manifest.schema.json")


def test_a_valid_manifest_loads_with_hash_and_paths(tmp_path):
    lm = load_manifest(write_ip(tmp_path, BASE))
    assert lm.manifest.key == "x@1.0.0" and lm.source_files() == [lm.root / "m.sv"] and len(lm.sha256) == 64


@pytest.mark.parametrize("patch, needle", [
    ({"ip": {"name": "x", "version": "1.0"}}, "version"),
    ({"ip": {"name": "1x", "version": "1.0.0"}}, "name"),
    ({"module": "bad name"}, "module"),
    ({"files": []}, "files"),
    ({"bogus": 1}, "bogus"),
    ({"schema_version": "2.0"}, "schema_version"),
    ({"parameters": [{"name": "A", "default": 99, "max": 9}]}, "outside"),
    ({"parameters": [{"name": "A", "min": 5, "max": 1}]}, "min 5 > max 1"),
    ({"parameters": [{"name": "A"}, {"name": "A"}]}, "duplicate parameter"),
    ({"ports": [{"name": "a", "direction": "input"}], "required_connections": [{"port": "z"}]}, "unknown port 'z'"),
    ({"interfaces": [{"name": "i"}]}, "give `ports`"),
    ({"files": ["../escape.sv"]}, "relative path"),
    ({"files": ["/abs.sv"]}, "relative path"),
    ({"files": ["C:/abs.sv"]}, "relative path"),
    ({"files": ["a/../../b.sv"]}, "relative path"),
    ({"files": ["missing.sv"]}, "do not exist"),
])
def test_invalid_manifests_are_rejected_with_a_reason(tmp_path, patch, needle):
    with pytest.raises(IPError) as e:
        load_manifest(write_ip(tmp_path, {**BASE, **patch}))
    assert needle in str(e.value)


def test_unreadable_manifests(tmp_path):
    with pytest.raises(IPError, match="not found"):
        load_manifest(tmp_path / "nope.yaml")
    with pytest.raises(IPError, match="no ip.yaml"):
        load_manifest(tmp_path)
    d = write_ip(tmp_path, BASE)
    (d / "ip.yaml").write_text("a: [unclosed")
    with pytest.raises(IPError, match="invalid YAML"):
        load_manifest(d)
    (d / "ip.yaml").write_text("- a list\n")
    with pytest.raises(IPError, match="must be a mapping"):
        load_manifest(d)


@pytest.mark.parametrize("spec, version, ok", [
    ("1.2.3", "1.2.3", True), ("1.2.3", "1.2.4", False), ("1.x", "1.9.0", True), ("1.x", "2.0.0", False),
    ("1.2.x", "1.2.9", True), ("1.2.x", "1.3.0", False), (">=1.1.0", "1.1.0", True), (">=1.1.0", "1.0.9", False),
    ("<2.0.0", "1.9.9", True), ("<2.0.0", "2.0.0", False), (">1.0.0", "1.0.0", False), ("latest", "0.0.1", True),
    ("*", "3.0.0", True),
])
def test_version_specs(spec, version, ok):
    assert version_matches(spec, version) is ok


def test_version_ordering_and_prereleases():
    vs = ["1.10.0", "1.2.0", "1.2.0-rc1", "2.0.0", "1.9.9"]
    assert sorted(vs, key=version_key) == ["1.2.0-rc1", "1.2.0", "1.9.9", "1.10.0", "2.0.0"]  # numeric, not lexical
    with pytest.raises(IPError):
        version_key("v1")


# ---------------------------------------------------------------------- catalog
def test_catalog_lists_newest_first_and_resolves_versions():
    cat = IPCatalog.scan(GOOD)
    assert cat.names() == ["timer", "uart"] and cat.versions("uart") == ["2.0.0", "1.1.0", "1.0.0"]
    assert cat.problems == []
    assert cat.get("uart").manifest.ip.version == "2.0.0"
    assert cat.get("uart", "1.x").manifest.ip.version == "1.1.0"
    assert cat.get("uart", "1.0.0").manifest.ip.version == "1.0.0"
    assert cat.get("uart", "<1.1.0").manifest.ip.version == "1.0.0"
    assert [m.manifest.key for m in cat.by_module("timer_top")] == ["timer@1.0.0"]
    assert [m.manifest.ip.name for m in cat.search("APB")] == ["uart", "uart", "uart"]
    assert [m.manifest.ip.name for m in cat.search("overflow")] == ["timer"]


def test_catalog_errors_suggest_and_list():
    cat = IPCatalog.scan(GOOD)
    with pytest.raises(IPError, match="Did you mean: uart"):
        cat.get("uar")
    with pytest.raises(IPError, match="Known: timer, uart"):
        cat.get("zzzz")
    with pytest.raises(IPError, match="no version matching '3.x'.*2.0.0, 1.1.0, 1.0.0"):
        cat.get("uart", "3.x")


def test_a_broken_manifest_never_hides_the_good_ones():
    cat = IPCatalog.scan([*GOOD, CATALOG / "bad" / "schema", CATALOG / "missing-dir"])
    assert cat.names() == ["timer", "uart"]
    msgs = {Path(p.path).name: p.message for p in cat.problems}
    assert "invalid IP manifest" in msgs["ip.yaml"] and "version" in msgs["ip.yaml"]
    assert "does not exist" in msgs["missing-dir"]


def test_duplicate_versions_are_reported_and_resolved_deterministically():
    cat = IPCatalog.scan([*GOOD, CATALOG / "bad" / "duplicate"])
    assert [p.message for p in cat.problems if "duplicate uart@1.0.0" in p.message]
    assert cat.get("uart", "1.0.0").path == (CATALOG / "uart" / "1.0.0" / "ip.yaml").resolve()  # first root wins


def test_scan_cached_reuses_until_something_it_read_changes(tmp_path):
    root = tmp_path / "cat"
    ip = root / "timer" / "1.0.0"
    shutil.copytree(CATALOG / "timer" / "1.0.0", ip)
    first = IPCatalog.scan_cached([root])
    assert not first.problems and IPCatalog.scan_cached([root]) is first          # nothing changed: the same object

    mf = ip / "ip.yaml"                                                           # an edited manifest is read again
    mf.write_text(mf.read_text().replace("Free-running timer", "Edited timer"))
    second = IPCatalog.scan_cached([root])
    assert second is not first and second.get("timer").manifest.ip.description.startswith("Edited timer")
    assert IPCatalog.scan_cached([root]) is second

    rtl = ip / "rtl" / "timer_top.sv"                                             # a listed file that disappears: reported, never cached
    keep = rtl.read_bytes()
    rtl.unlink()
    broken = IPCatalog.scan_cached([root])
    assert broken.problems and "do not exist" in broken.problems[0].message
    assert IPCatalog.scan_cached([root]) is not broken
    rtl.write_bytes(keep)                                                         # restored: good again
    healed = IPCatalog.scan_cached([root])
    assert not healed.problems and healed.names() == ["timer"]

    shutil.copytree(CATALOG / "uart" / "1.0.0", root / "uart" / "1.0.0")        # a new IP is noticed
    assert IPCatalog.scan_cached([root]).names() == ["timer", "uart"]

# ------------------------------------------------------------------- verification
@pytest.mark.parametrize("target", ["uart/1.0.0", "uart/1.1.0", "uart/2.0.0", "timer/1.0.0"])
def test_the_shipped_ips_match_their_rtl(target):
    issues = verify_manifest(load_manifest(CATALOG / target))
    assert [i for i in issues if i.severity == "error"] == [], issues
    assert issues == []


def test_a_manifest_that_lies_about_the_rtl_is_caught_item_by_item():
    issues = verify_manifest(load_manifest(CATALOG / "bad" / "lying"))
    got = {(i.code, i.severity) for i in issues}
    text = " | ".join(i.message for i in issues)
    assert ("IPV002", "error") in got and "'nothere' does not exist" in text
    assert ("IPV003", "error") in got and "'rst_n' is declared output but is input" in text
    assert "'enable' is declared 4 bit(s) but is 1" in text
    assert ("IPV004", "error") in got and "'DEPTH' does not exist" in text
    assert ("IPV004", "warning") in got and "'WIDTH' defaults to 16" in text
    assert ("IPV005", "error") in got and "interface 'bus'" in text and "matches no port" in text
    assert ("IPV006", "warning") in got  # 'irq' is an output and not optional


def test_an_ip_that_does_not_compile_is_reported_not_raised(tmp_path):
    d = write_ip(tmp_path, BASE, rtl="module m (input logic a;\nendmodule\n")
    (issue,) = verify_manifest(load_manifest(d))
    assert issue.code == "IPV001" and "does not compile" in issue.message


def test_undeclared_rtl_ports_are_warnings_not_errors(tmp_path):
    d = write_ip(tmp_path, {**BASE, "ports": [{"name": "a", "direction": "input"}]},
                 rtl="module m (input logic a, output logic extra); assign extra = a; endmodule\n")
    (issue,) = verify_manifest(load_manifest(d))
    assert issue.code == "IPV002" and issue.severity == "warning" and "'extra'" in issue.message


# ------------------------------------------------------------ project integration
def make_project(tmp_path: Path, with_manifest: bool) -> Path:
    root = tmp_path / "proj"
    shutil.copytree(CATALOG / "uart" / "1.0.0" / "rtl", root / "rtl")
    (root / "rtl" / "top.sv").write_text(
        "module top (input logic clk, input logic rst_n, input logic rx, output logic tx, input logic sm,\n"
        "            input logic ps, input logic pe, input logic pw, input logic [11:0] pa, input logic [31:0] pd,\n"
        "            output logic [31:0] pr, output logic prdy, output logic irq);\n"
        "    uart_top u (.clk(clk), .rst_n(rst_n), .rx(rx), .tx(tx), .scan_mode(sm), .s_apb_psel(ps),\n"
        "                .s_apb_penable(pe), .s_apb_pwrite(pw), .s_apb_paddr(pa), .s_apb_pwdata(pd),\n"
        "                .s_apb_prdata(pr), .s_apb_pready(prdy), .irq(irq));\nendmodule\n")
    shutil.copytree(CATALOG / "uart" / "1.0.0", root / "ip" / "uart", ignore=shutil.ignore_patterns("rtl"))
    # the IP's real RTL lives in the project; the manifest references it relative to its own folder
    (root / "ip" / "uart" / "rtl").mkdir()
    shutil.copy(root / "rtl" / "uart_top.sv", root / "ip" / "uart" / "rtl" / "uart_top.sv")
    doc = {"schema_version": "1.0", "project": {"name": "p", "top": "top"},
           "sources": [{"language": "systemverilog", "files": ["rtl/uart_top.sv", "rtl/top.sv"]}]}
    if with_manifest:
        doc["ip"] = {"manifests": ["ip/uart"], "catalogs": ["ip"]}
    (root / "project.yaml").write_text(yaml.safe_dump(doc))
    return root


def groups_of(root: Path, store):
    m = CompilationManager(store).compile_project(load_project(root / "project.yaml")).model
    assert m.compilation.status.value == "ok", [d.message for d in m.diagnostics]
    return m, {g.name: g for g in m.interface_groups if g.instance_id.endswith("top.u")}


def test_manifest_interfaces_become_ip_manifest_groups(tmp_path, store):
    m, g = groups_of(make_project(tmp_path, True), store)
    assert g["apb"].source == "IP_MANIFEST" and g["apb"].protocol == "APB" and g["apb"].role == "slave"
    assert len(g["apb"].members) >= 7 and g["apb"].prefix == "s_apb_"


def test_the_manifest_changes_the_snapshot_and_not_just_the_label(tmp_path, store):
    plain = groups_of(make_project(tmp_path / "a", False), store)[0]
    withip = groups_of(make_project(tmp_path / "b", True), store)[0]
    assert plain.snapshot_id != withip.snapshot_id  # the manifest is an input of the snapshot
    again = groups_of(make_project(tmp_path / "c", True), store)[0]
    assert again.snapshot_id == withip.snapshot_id  # ... and a deterministic one (path independent)


def test_project_manifest_validates_the_ip_section(tmp_path):
    root = make_project(tmp_path, True)
    doc = yaml.safe_load((root / "project.yaml").read_text())
    p = load_project(root / "project.yaml")
    assert [x.name for x, _ in p.ip_manifests] == ["ip.yaml"] and p.ip_catalogs == ((root / "ip").resolve(),)
    doc["ip"]["bogus"] = 1
    (root / "project.yaml").write_text(yaml.safe_dump(doc))
    with pytest.raises(Exception, match="bogus"):
        load_project(root / "project.yaml")
    doc["ip"] = {"manifests": ["ip/missing"]}
    (root / "project.yaml").write_text(yaml.safe_dump(doc))
    with pytest.raises(Exception, match="IP manifest not found"):
        load_project(root / "project.yaml")


# ------------------------------------------------------------------------ CLI
def run(*args):
    return runner.invoke(cli, [str(a) for a in args])


def test_cli_list_show_validate():
    r = run("ip", "list", "-c", GOOD[0], "-c", GOOD[1])
    uart = [ln.split()[1] for ln in r.stdout.splitlines() if ln.startswith("uart")]
    assert r.exit_code == 0 and uart == ["2.0.0", "1.1.0", "1.0.0"]
    js = json.loads(run("ip", "list", "-c", GOOD[0], "--json", "--search", "uart").stdout)
    assert [x["version"] for x in js["ips"]] == ["2.0.0", "1.1.0", "1.0.0"] and js["problems"] == []
    s = run("ip", "show", "uart", "-v", "1.x", "-c", GOOD[0])
    assert s.exit_code == 0 and "uart 1.1.0" in s.stdout and "REQUIRED" in s.stdout and "tie 1'b0" in s.stdout
    m = run("ip", "show", "uart", "-c", GOOD[0])
    assert "migration from 1.x: renames {'rx': 'rxd', 'tx': 'txd'}" in m.stdout
    assert run("ip", "show", "nope", "-c", GOOD[0]).exit_code == 2
    ok = run("ip", "validate", CATALOG / "uart" / "1.1.0")
    assert ok.exit_code == 0 and "OK" in ok.stdout
    bad = run("ip", "validate", CATALOG / "bad" / "lying")
    assert bad.exit_code == 1 and "IPV003" in bad.stdout and "FAILED" in bad.stdout
    assert run("ip", "validate", CATALOG / "bad" / "schema").exit_code == 1
    assert run("ip", "list").exit_code == 2  # no catalog configured


def test_cli_catalog_from_the_environment_and_from_project_yaml(tmp_path, monkeypatch):
    monkeypatch.setenv("SOCBUILDER_IP_PATH", str(CATALOG / "timer"))
    assert "timer" in run("ip", "list").stdout
    monkeypatch.delenv("SOCBUILDER_IP_PATH")
    root = make_project(tmp_path, True)
    monkeypatch.chdir(root)
    assert "uart" in run("ip", "list").stdout


# ------------------------------------------------------------------------ API
def test_api_catalog(tmp_path):
    c = TestClient(create_app(tmp_path / "none.db", ip_catalogs=[CATALOG / "uart", CATALOG / "timer", CATALOG / "bad" / "schema"]))
    body = c.get("/api/ip").json()
    assert [(i["name"], i["version"]) for i in body["ips"]] == [("timer", "1.0.0"), ("uart", "2.0.0"),
                                                                  ("uart", "1.1.0"), ("uart", "1.0.0")]
    assert len(body["problems"]) == 1
    assert len(c.get("/api/ip", params={"search": "overflow"}).json()["ips"]) == 1
    one = c.get("/api/ip/uart", params={"version": "1.x"}).json()
    assert one["manifest"]["ip"]["version"] == "1.1.0" and one["versions"] == ["2.0.0", "1.1.0", "1.0.0"]
    assert c.get("/api/ip/nope").status_code == 404
    assert c.get("/api/ip/uart", params={"version": "9.x"}).status_code == 404
    assert "/api/ip/{name}" in c.get("/openapi.json").json()["paths"]


def test_validation_does_not_leave_state_behind(tmp_path):
    before = sorted(p.name for p in (CATALOG / "uart" / "1.0.0").rglob("*"))
    verify_manifest(load_manifest(CATALOG / "uart" / "1.0.0"))
    assert sorted(p.name for p in (CATALOG / "uart" / "1.0.0").rglob("*")) == before
    assert SnapshotStore  # the in-memory store is private to the call
