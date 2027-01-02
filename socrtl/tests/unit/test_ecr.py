import json

import pytest

from socrtl.services.ecr_service import EcrError, export_ecr, new_ecr


def test_ecr_new_and_export_lists_its_applied_changes(tmp_path):
    folder = new_ecr(tmp_path, "ecr0001", "Add <Q-channel>")
    assert folder == tmp_path / "spec" / "ecr" / "ECR0001"
    with pytest.raises(EcrError):
        new_ecr(tmp_path, "ECR0001")
    with pytest.raises(EcrError):
        new_ecr(tmp_path, "../x1")
    for name, ref in (("c1", "ECR0001"), ("c2", "ECR0002")):
        (tmp_path / "changes" / name).mkdir(parents=True)
        (tmp_path / "changes" / name / "applied.json").write_text(json.dumps(
            {"applied_at": "2026-12-31T00:00:00+00:00", "summary": [f"edit of {name}"], "trace": {"refs": [ref]}}))
    page = export_ecr(tmp_path, "ECR0001", tmp_path / "changes").read_text(encoding="utf-8")
    assert "Add &lt;Q-channel&gt;" in page and "not decided" in page and "Background / Problem" in page
    assert "edit of c1" in page and "edit of c2" not in page


def test_ecr_export_refuses_a_broken_file(tmp_path):
    (new_ecr(tmp_path, "ECR0003") / "ecr.yaml").write_text("collaterals: [RTL]\n")
    with pytest.raises(EcrError):
        export_ecr(tmp_path, "ECR0003")


def test_ecr_follows_trace_settings_and_embeds_pictures(tmp_path):
    (tmp_path / "project.yaml").write_text('trace:\n  links:\n    RM: "http://redmine/issues/{n}"\n')
    with pytest.raises(EcrError):
        new_ecr(tmp_path, "ECR1")
    folder = new_ecr(tmp_path, "ECR0004")
    spec = folder / "ecr.yaml"
    spec.write_text(spec.read_text().replace("redmine: ''", "redmine: RM304108"))
    (folder / "images").mkdir()
    (folder / "images" / "a.png").write_bytes(b"png")
    (folder / "rationale.md").write_text("![shot](images/a.png)\n")
    page = export_ecr(tmp_path, "ECR0004").read_text(encoding="utf-8")
    assert 'href="http://redmine/issues/304108"' in page and "data:image/png;base64," in page


def test_ecr_shows_in_the_spec_of_its_ips_and_a_broken_one_is_said(tmp_path):
    from socrtl.services.ecr_service import record, records_of
    from socrtl.services.spec_export import render_spec
    from socrtl.services.spec_service import new_spec

    folder = new_ecr(tmp_path, "ECR0005", "Widen <cfg>")
    spec = folder / "ecr.yaml"
    spec.write_text(spec.read_text().replace("ips: []", "ips: [dma]"))
    (folder / "rationale.md").write_text("# Rationale\n\n## Background\n\nToo narrow.\n")
    assert record(tmp_path, "ECR0005")["why"] == "Too narrow." and record(tmp_path, "ECR0009") is None
    new_spec(None, tmp_path, "dma")
    page = render_spec(None, tmp_path, "dma")
    assert "ECR history" in page and "Widen &lt;cfg&gt;" in page and "Too narrow." in page
    spec.write_text("collaterals: [RTL]\n")
    assert "cannot be read" in record(tmp_path, "ECR0005")["title"] and records_of(tmp_path, "dma") == []


def test_ecr_screen_routes(tmp_path):
    from threading import RLock

    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from socrtl.apps.api.spec_routes import register

    app = FastAPI()
    register(app, lambda: None, RLock(), None, lambda: tmp_path, lambda: tmp_path / "changes")
    c = TestClient(app)
    assert c.post("/api/spec/ecr/new", json={"id": "ECR0007", "title": "t"}).json() == {"id": "ECR0007"}
    got = c.get("/api/spec/ecr/open", params={"id": "ECR0007"}).json()
    body = {"id": "ECR0007", "data": {**got["data"], "ips": ["dma"]}, "rationale": "## Why\n\nBecause.\n", "version": got["version"]}
    assert c.post("/api/spec/ecr/save", json=body).status_code == 200
    assert c.post("/api/spec/ecr/save", json=body).status_code == 422   # changed since it was opened
    new_ecr(tmp_path, "ECR0001")
    rows = c.get("/api/spec/ecr", params={"ips": "DMA"}).json()["ecrs"]
    assert [(r["id"], r["matches"]) for r in rows] == [("ECR0007", True), ("ECR0001", False)]
    assert "Because." in c.get("/api/spec/ecr/preview", params={"id": "ECR0007"}).json()["html"]
    shot = c.post("/api/spec/image", json={"ip": "ecr/ECR0007", "name": "a.png", "data": "cG5n"})
    assert shot.status_code == 200 and (tmp_path / "spec" / "ecr" / "ECR0007" / "images" / "a.png").is_file()
    assert c.post("/api/spec/preview-section", json={"ip": "ecr/ECR0007", "id": "rationale", "text": "x"}).status_code == 200
    assert c.post("/api/spec/image", json={"ip": "ecr/..", "name": "a.png", "data": "cG5n"}).status_code == 422


def test_url_references_are_not_ecr_records_and_the_dossier_lists_records(tmp_path):
    from socrtl.services.ecr_service import record
    from socrtl.services.export_service.dossier import _changes_v2

    new_ecr(tmp_path, "ECR0008", "Listed")
    assert record(tmp_path, "http://redmine/issues/1") is None
    assert "Listed" in _changes_v2({"change_sets": [{"refs": ["ECR0008"]}]}, None, tmp_path)


def test_spec_names_ignore_case_and_signals_and_dossier_records_work(tmp_path):
    from threading import RLock

    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from socrtl.apps.api.spec_routes import register
    from socrtl.services.ecr_service import records_of
    from socrtl.services.spec_export import render_spec
    from socrtl.services.spec_service import SpecError, new_spec

    new_spec(None, tmp_path, "rgx")
    with pytest.raises(SpecError):
        new_spec(None, tmp_path, "RGX")
    spec = new_ecr(tmp_path, "ECR0001", "Case") / "ecr.yaml"
    spec.write_text(spec.read_text().replace("ips: []", "ips: [RGX]"))
    assert [r["id"] for r in records_of(tmp_path, "rgx")] == ["ECR0001"]
    other = tmp_path / "other"
    new_spec(None, other, "temp")
    (other / "spec" / "temp" / "spec.yaml").write_text("module: rgx\ndraft: true\n")
    assert "ECR history" in render_spec(None, other, "temp", records_root=tmp_path)
    app = FastAPI()
    register(app, lambda: None, RLock(), None, lambda: tmp_path)
    got = TestClient(app).get("/api/spec/signals", params={"ip": "ecr/ECR0001"})
    assert got.status_code == 200 and "signals" in got.json()


def test_delete_and_clone(tmp_path):
    from socrtl.services.ecr_service import clone_ecr, delete_ecr, delete_spec
    from socrtl.services.spec_service import new_spec

    first = new_ecr(tmp_path, "ECR0001", "Base")
    assert clone_ecr(tmp_path, first, "ECR0002") == "ECR0002"
    assert "Base" in (tmp_path / "spec" / "ecr" / "ECR0002" / "ecr.yaml").read_text()
    with pytest.raises(EcrError):
        clone_ecr(tmp_path, first, "ECR0002")
    new_spec(None, tmp_path, "dma")
    for bad in ("ecr", "DMA", "..", "none"):
        with pytest.raises(EcrError):
            delete_spec(tmp_path, bad)
    delete_spec(tmp_path, "dma")
    delete_ecr(tmp_path, "ECR0001")
    assert not first.exists() and not (tmp_path / "spec" / "dma").exists() and (tmp_path / "spec" / "ecr" / "ECR0002").is_dir()


def test_code_and_diff_blocks():
    from socrtl.services.spec_export import markdown

    html = markdown("```tcl\nset a \"x<y\" # note\n```\n\n```diff\n@@ -1 +1 @@\n-old\n+new\n```\n\n```foo\n<b>\n```")
    assert '<span class="c-k">set</span>' in html and "x&lt;y" in html and '<span class="c-c"># note</span>' in html
    assert '<span class="d-del">-old</span>' in html and '<span class="d-add">+new</span>' in html
    assert "&lt;b&gt;" in html and "<b>" not in html


def test_the_ecr_history_covers_sub_blocks_of_the_scope(tmp_path):
    from socrtl.services.spec_export import _only_ecrs, render_spec
    from socrtl.services.spec_service import new_spec

    new_spec(None, tmp_path, "top", blocks_planned=["u_fifo"])
    for name, ip in (("ECR0001", "U_FIFO"), ("ECR0002", "elsewhere")):
        f = new_ecr(tmp_path, name, f"title of {name}") / "ecr.yaml"
        f.write_text(f.read_text().replace("ips: []", f"ips: [{ip}]"))
    page = render_spec(None, tmp_path, "top")
    assert "title of ECR0001" in page and "Sub-block u_fifo" in page and "title of ECR0002" not in page
    assert "'ECR0001'" in _only_ecrs("<body></body>", ["ECR0001"]) and _only_ecrs("x", []) == "x"


def test_reuse_between_specs_and_ecrs(tmp_path):
    from socrtl.services import spec_reuse as R
    from socrtl.services.ecr_service import render_ecr
    from socrtl.services.spec_service import new_spec

    new_spec(None, tmp_path, "dma")
    d = tmp_path / "spec"
    (d / "dma" / "images").mkdir()
    (d / "dma" / "images" / "a.png").write_bytes(b"png")
    (d / "dma" / "sections" / "overview.md").write_text(
        "## Notes {#sec-n}\n\nTable: Prio {#tbl-p}\n| A | B |\n|---|---|\n| 1 | 2 |\n\n![shot](images/a.png){#fig-a}\n")
    assert {k: v[0] for k, v in R.items(d, "spec", "dma").items()} == {"sec-n": "Section", "tbl-p": "Table", "fig-a": "Figure"}
    folder = new_ecr(tmp_path, "ECR0001")
    (folder / "rationale.md").write_text("{{include: spec/dma#sec-n}}\n\nSee [@spec:dma#tbl-p].\n\n{{include: spec/dma#none}}\n")
    page = render_ecr(tmp_path, "ECR0001")
    assert "<td>1</td>" in page and "data:image/png;base64," in page and "cannot include spec/dma#none" in page
    assert "<i>Prio</i> (dma)" in page
    text = R.copy_item(d, "spec", "dma", "fig-a", "ecr", "ECR0001")
    assert "images/a.png" in text and (folder / "images" / "a.png").is_file()
    (folder / "rationale.md").write_text("## L {#sec-l}\n\n{{include: ecr/ECR0001#sec-l}}\n")
    assert "cannot include" in render_ecr(tmp_path, "ECR0001")   # a loop ends
    with pytest.raises(R.ReuseError):
        R.items(d, "spec", "..")


def test_code_fences_includes_listings_and_the_reserved_name(tmp_path):
    from socrtl.services import spec_format as F
    from socrtl.services.spec_export import SPEC_DIR, markdown, preview_section
    from socrtl.services.spec_reuse import expand
    from socrtl.services.spec_service import SpecError, new_spec

    page = markdown("````tcl\nset a 1\n```\nset b 2\n````\nafter")
    assert page.count('<div class="codebox">') == 1 and '<span class="c-k">set</span> b 2' in page and "<p>after</p>" in page
    kept = "```text\n{{include: spec/a#b}}\n[@spec:a#b]\n```"
    assert expand(kept, tmp_path) == kept and "cannot include" in expand("{{include: spec/a#b}}", tmp_path)
    refs: dict[str, str] = {}
    body = F.number(1, markdown("Listing: Clocks {#code-c}\n```sdc\nx\n```\n\nTable: T {#tbl-t}\n| A |\n|---|\n"), refs)
    assert refs == {"code-c": "Listing 1-1", "tbl-t": "Table 1-1"} and "Listing 1-1. Clocks" in body
    with pytest.raises(SpecError):
        new_spec(None, tmp_path, "ECR")
    new_spec(None, tmp_path, "dma")
    preview_section(tmp_path, "dma", "overview", "x")
    assert SPEC_DIR.get() is None


def test_applied_ecrs_link_to_their_diff():
    from socrtl.services.ecr_service import records_table

    row = {"id": "ECR0001", "title": "t", "status": "", "scope": "This block, Applied in RTL", "redmine": "", "link": None,
           "why": "", "impact": ""}
    assert "dxEcr('ECR0001')" in records_table([row])


def test_export_writes_review_pages_and_an_external_rationale_can_be_saved(tmp_path):
    from threading import RLock

    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from socrtl.apps.api.spec_routes import register
    from socrtl.services.spec_export import export_spec
    from socrtl.services.spec_service import new_spec

    new_spec(None, tmp_path, "dma")
    f = new_ecr(tmp_path, "ECR0001") / "ecr.yaml"
    f.write_text(f.read_text().replace("ips: []", "ips: [dma]"))
    assert (export_spec(None, tmp_path, "dma").parent / "ECR0001_review.html").is_file()
    app = FastAPI()
    register(app, lambda: None, RLock(), None, lambda: tmp_path / "here")
    c = TestClient(app)
    got = c.get("/api/spec/ecr/external/text", params={"path": str(f)}).json()
    body = {"path": str(f), "id": "rationale", "text": "new", "version": got["version"]}
    assert c.post("/api/spec/ecr/external/text", json=body).status_code == 200
    assert (f.parent / "rationale.md").read_text() == "new" and c.post("/api/spec/ecr/external/text", json=body).status_code == 422


def test_overlapping_ecrs_and_git_commits(tmp_path):
    import shutil
    import subprocess

    from socrtl.services.ecr_service import commits_of, overlaps

    for name in ("ECR0001", "ECR0002"):
        f = new_ecr(tmp_path, name) / "ecr.yaml"
        f.write_text(f.read_text().replace("ips: []", "ips: [dma]"))
    assert [o["id"] for o in overlaps(tmp_path, "ECR0001")] == ["ECR0002"]
    assert commits_of(tmp_path, "ECR0001") == [] or shutil.which("git")
    if shutil.which("git"):
        run = lambda *a: subprocess.run(["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@t", *a], check=True, capture_output=True)
        run("init", "-q")
        for message in ("[ECR0001] widen", "ECR00010 other"):
            run("commit", "-q", "--allow-empty", "-m", message)
        assert [c[3] for c in commits_of(tmp_path, "ECR0001")] == ["[ECR0001] widen"]


def test_register_suggestions_read_only_the_tables_they_need(tmp_path):
    from threading import RLock
    from types import SimpleNamespace

    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from socrtl.apps.api.spec_routes import register

    def never():
        raise AssertionError("the whole design was loaded")

    spec = tmp_path / "spec" / "ip" / "spec.yaml"
    spec.parent.mkdir(parents=True)
    spec.write_text("instance: top\n")
    app = FastAPI()
    register(app, never, RLock(), None, lambda: tmp_path, None, lambda attrs: SimpleNamespace(instances=(), files=()))
    assert TestClient(app).get("/api/spec/registers", params={"ip": "ip"}).json() == {"registers": []}


def test_registers_are_imported_and_drawn(tmp_path):
    from socrtl.services import spec_regmap as R

    rows = R.import_rows("a.csv", "Offset,Name,Bits,Access\n0x00,CTRL,0,RW\n0x00,CTRL,3:1,RO\n")
    xml = ('<m:c xmlns:m="x"><m:register><m:name>CTRL</m:name><m:addressOffset>\'h4</m:addressOffset><m:size>32</m:size>'
           '<m:field><m:name>EN</m:name><m:bitOffset>0</m:bitOffset><m:bitWidth>1</m:bitWidth><m:access>read-write</m:access></m:field></m:register></m:c>')
    assert R.import_rows("a.xml", xml) == [["0x04", "CTRL", "0", "RW", "", "EN"]]
    rdl = 'addrmap a { reg { field { sw=rw; desc="go"; } EN[1] = 0; field { sw=r; } ST[3:1]; } CTRL @ 0x8; };'
    assert R.import_rows("a.rdl", rdl) == [["0x08", "CTRL", "0", "RW", "0", "EN: go"], ["0x08", "CTRL", "3:1", "RO", "", "ST"]]
    for name, text in (("a.rdl", "reg t { field {} f; }; t r @ 0;"), ("a.xml", "<!DOCTYPE a><a/>"), ("a.txt", "x"), ("a.csv", "x,y\n")):
        with pytest.raises(R.RegError):
            R.import_rows(name, text)
    picture = R.bitfields(R.table(rows))
    assert picture.count("<svg") == 1 and "[3:1] RO" in picture and R.bitfields("| A |\n|---|\n") == ""


def test_strict_spec_check(tmp_path):
    from socrtl.services.spec_service import check_spec, new_spec

    new_spec(None, tmp_path, "ip")
    s = tmp_path / "spec" / "ip" / "sections"
    (s / "registers.md").write_text("| Offset | Name | Bits |\n|---|---|---|\n| 0x0 | A | 3:0 |\n| 0x0 | A | 2 |\n| 0x0 | B | 0 |\n| 0x6 | C | 0 |\n")
    (s / "overview.md").write_text("[@tbl-none] ![x](images/none.png)\n")
    loose = check_spec(None, tmp_path, "ip")
    found = check_spec(None, tmp_path, "ip", strict=True)
    extra = "\n".join(found[len(loose):])
    for text in ("bits [2:2] are used twice", "A and B: same offset", "0x6 is not a multiple of 4", "[@tbl-none] has no target", "images/none.png is missing"):
        assert text in extra


def test_text_marks_leave_rtl_expressions_alone():
    from socrtl.services import spec_format as F
    from socrtl.services.spec_export import markdown

    for text in ("!a && !b", "a ^ b ^ c", "~req & ~ack", "x != y!", "~/dir~", "`!rst! t~su~`"):
        out = F.inline(text)
        assert not any(t in out for t in ("nbar", "<sub>", "<sup>", "<s>")), (text, out)
    out = F.inline("!rst_n! t~su~ 2^32^ ~~old~~ {small:x}")
    for tag in ('class="nbar">rst_n<', "<sub>su</sub>", "<sup>32</sup>", "<s>old</s>", 'class="sz-small"'):
        assert tag in out, tag
    page = markdown("1. reset\n2. start\n\nWarning: hot\nsurface\n\n---\n\nNote: n")
    assert '<ol start="1"><li>reset</li><li>start</li></ol>' in page and "<hr>" in page
    assert '<div class="callout warning"><b>Warning:</b> hot surface</div>' in page and 'callout note' in page


def test_drawing_styles_groups_parents_and_notes():
    from socrtl.services.spec_drawing import drawing

    plain = drawing('shape a box blue "A"\nshape b box blue "B"\nwire a b bus "x"')
    assert 'stroke-width="3.5"' in plain and plain.count("<svg") == 1
    page = drawing("\n".join([
        'shape p box gray "Parent"', 'shape a box blue dashed "A\\nsecond" in p', 'shape b box blue "B" in p', 'shape c box green "C"',
        'shape clk box white "clk"', 'wire a b both dashed red "req" note "2-FF sync"', 'wire b c arrow', 'wire clk c top "clk"',
        'group g blue dotted "PD" : c', 'note a "added"', 'legend "dashed = planned"', 'same a c']))
    for piece in ("Parent", "PD", "2-FF sync", "dashed = planned", "marker-start", "da-red", 'stroke-dasharray="7 4"', "<tspan", "added"):
        assert piece in page, piece
    assert "Parent" in drawing('shape p box gray "Parent"\nshape a box blue "A" in p\nshape x box blue "X"\nwire x p')
    for bad in ('shape a box blue "A" in a', 'shape a box blue "A"\ngroup g red "G" : z', 'direction down\nshape a box blue "A"\nsame a a'):
        with pytest.raises(ValueError):
            drawing(bad)


def test_waveform_state_machine_and_bits_additions():
    from socrtl.services.spec_figures import figure

    wave = figure("timing", 'clk : clock 8 /2\nnclk : clock_inv 8\nreq : 0 1 z x . . . .\ngap : 0 1\narrow req@1 -> nclk@3 red dashed "2 cyc"\n'
                            'span 1..3 "burst"\nmark 2 "T0"\nnote 2 "driven low"\ngap 5 "later"')
    for piece in ("2 cyc", "burst", "T0", "driven low", "later", 'stroke-dasharray="5 3"', "\u2460"):
        assert piece in wave, piece
    fsm = figure("fsm", 'state ERR red dashed "irq=1"\nIDLE -> RUN : go\nRUN -> ERR : bad [red dashed]')
    assert "irq=1" in fsm and "#c62828" in fsm and ">reset<" in fsm and "[red" not in fsm
    assert "BURST" in figure("bits", "31:16 RSVD RO 0\n15:8 BURST RW 0\n0 EN RW 0")
    for kind, bad in (("timing", "arrow a@1 -> b@2\na : 0"), ("timing", "a : 0\nspan 9999999..1"), ("bits", "0:5 X")):
        assert "not drawn" in figure(kind, bad)


def test_rich_tables():
    from socrtl.services.spec_export import markdown

    page = markdown("{merge}\n| Signal | Before | > |\n| ^ | Width | Clock |\n|:---|:---:|---:|\n| cfg | {bg:yellow} 16 | a\\\\b |\n")
    assert '<th rowspan="2" style="text-align:left">Signal</th>' in page and 'colspan="2"' in page
    assert "background:#fff3b0" in page and "a<br>b" in page and "merge" not in page
    plain = markdown("| op | note |\n|---|---|\n| ^ | > |\n")
    assert "<td>^</td><td>&gt;</td>" in plain and "colspan" not in plain


def test_review_fixes_for_merges_fsm_registers_and_git(tmp_path):
    from socrtl.services import spec_regmap as R
    from socrtl.services.ecr_service import commits_of, overlaps
    from socrtl.services.spec_export import markdown
    from socrtl.services.spec_figures import figure
    from socrtl.services.spec_service import check_spec, new_spec

    assert "not drawn" in figure("fsm", "state A red")
    across = markdown("{merge}\n| H | B |\n|---|---|\n| ^ | 1 |\n")
    assert "rowspan" not in across and "<td>^</td>" in across
    shape = markdown("{merge}\n| a | b | c |\n|---|---|---|\n| X | > | 1 |\n| ^ | 2 | 3 |\n")
    assert 'colspan="2"' in shape and "rowspan" not in shape and "<td>^</td><td>2</td><td>3</td>" in shape
    block = markdown("{merge}\n| a | b | c |\n|---|---|---|\n| X | > | 1 |\n| ^ | ^ | 3 |\n")
    assert '<td colspan="2" rowspan="2">X</td>' in block and "<tr><td>3</td></tr>" in block
    rows = "| Offset | Name | Bits |\n|---|---|---|\n| 0x0 | A | 0 |\n| ^ | | 1 |\n"
    assert [len(v) for v in R.registers(rows).values()] == [2] and not R.registers("```text\n" + rows + "```\n")
    assert R.from_systemrdl("reg { field {} f[0:3]; } A @ 0;")[0][2] == "3:0"
    log = [["a1", "d", "me", "s", "fix [ECR0001]"], ["a2", "d", "me", "t", "ECR00012"]]
    new_ecr(tmp_path, "ECR0001")
    assert [c[0] for c in commits_of(tmp_path, "ECR0001", log=log)] == ["a1"]
    new_spec(None, tmp_path, "dma")
    (tmp_path / "spec" / "dma" / "spec.yaml").write_text("module: dma_core\ndraft: true\n")
    for name, ip in (("ECR0001", "dma"), ("ECR0002", "dma_core")):
        f = tmp_path / "spec" / "ecr" / name / "ecr.yaml"
        if not f.is_file():
            new_ecr(tmp_path, name)
        f.write_text(f.read_text().replace("ips: []", f"ips: [{ip}]"))
    assert [o["id"] for o in overlaps(tmp_path, "ECR0001")] == ["ECR0002"]
    (tmp_path / "spec" / "dma" / "sections" / "overview.md").write_text("[@sec-ecr] [@sec-history]\n````c\n```\n[@none]\n````\n")
    assert not [p for p in check_spec(None, tmp_path, "dma", strict=True) if "has no target" in p]


def test_coloured_arrowheads_and_a_late_arrow_stays_inside():
    from socrtl.services.spec_figures import figure

    wave = figure("timing", "a : 0 1\nb : 0 1\narrow a@1 -> b@6 red")
    assert 'marker id="fa-c62828"' in wave and "url(#fa-c62828)" in wave and 'viewBox="0 0 414 ' in wave
