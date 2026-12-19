"""socbuilder io ...: IO Studio - one .io definition per module from the elaborated design, rules and a loaded .io."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated

import typer

from socrtl.model.persistence import SnapshotStore

io_app = typer.Typer(help="IO Studio: generate, compare, validate and export .io files (state in io/<module>.iostate.json).",
                     no_args_is_help=True)

ProjectOpt = Annotated[Path | None, typer.Option("--project", "-p", help="project.yaml (default: ./project.yaml or the snapshot's).")]
DbOpt = Annotated[Path | None, typer.Option("--db", help="Design database (default: $SOCBUILDER_DB or ./.socrtl/design.db).")]
JsonOpt = Annotated[bool, typer.Option("--json", help="Machine-readable output.")]


def _fail(msg: str, code: int = 2) -> typer.Exit:
    typer.echo(f"error: {msg}", err=True)
    return typer.Exit(code)


def _ctx(project: Path | None, db: Path | None):
    from socrtl.apps.cli.edit import _db, _load_project

    with SnapshotStore(_db(db)) as s:
        sid = s.latest_snapshot_id()
        if sid is None:
            raise _fail("the database has no snapshots: run 'compile' first")
        model = s.load(sid)
    proj = _load_project(project, model)
    return model, Path(proj.manifest_path)


def _instances(model, items: list[str]) -> list[str]:
    """Instance paths, or a module name = every instance of it."""
    out: list[str] = []
    paths = {i.path for i in model.instances}
    for it in items:
        if it in paths:
            out.append(it)
            continue
        same = [i.path for i in model.instances if i.definition_name == it]
        if not same:
            raise _fail(f"{it}: neither an instance path nor a module of this design")
        out += same
    return out


def _state(model, pf: Path, module: str):
    from socrtl.services import io_service as IO

    st = IO.load_state(pf, module)
    if st is None:
        raise _fail(f"no IO Studio state for {module}: run 'io generate' or 'io load' first")
    return st


def _rulesets(rules: list[str] | None) -> list[dict] | None:
    if not rules:
        return None
    out: list[dict] = [{"builtin": "baseline.yaml"}]
    for r in rules:
        out.append({"path": str(Path(r).resolve())} if Path(r).is_file() else {"builtin": r})
    return out


def _errors(fn):
    from socrtl.iostudio.iofile import IoFormatError
    from socrtl.iostudio.rules import RuleError
    from socrtl.iostudio.studio import StudioError
    from socrtl.services.io_service import IoServiceError

    try:
        return fn()
    except (StudioError, IoServiceError, RuleError, IoFormatError) as exc:
        raise _fail(str(exc)) from None


def _print_summary(st, as_json: bool) -> None:
    from socrtl.iostudio import studio as S

    s = S.summary(st)
    if as_json:
        typer.echo(json.dumps(s, indent=1))
        return
    typer.echo(f"{s['module']}: {s['rows']} records x {s['columns']} columns, "
               + ", ".join(f"{n} {k}" for k, n in sorted(s["cells"].items()))
               + (f"; {s['pending_handoff']} pending TOP record(s)" if s["handoff"] else ""))


@io_app.command("rulesets")
def rulesets_cmd(as_json: JsonOpt = False) -> None:
    """The rulesets shipped with SoC Builder (baseline + examples); give your own file with --ruleset."""
    from socrtl.services import io_service as IO

    rs = IO.available_rulesets()
    if as_json:
        typer.echo(json.dumps(rs, indent=1))
        return
    for r in rs:
        typer.echo(f"{r['builtin']:<40} {r.get('level', ''):<8} {r.get('rules', '?'):>3} rules  "
                   f"{r.get('error') or r.get('description', '')[:70]}")


@io_app.command("list")
def list_cmd(project: ProjectOpt = None, db: DbOpt = None, as_json: JsonOpt = False) -> None:
    """IO Studio working states of this project (io/*.iostate.json)."""
    from socrtl.services import io_service as IO

    _, pf = _ctx(project, db)
    rows = IO.list_states(pf)
    if as_json:
        typer.echo(json.dumps(rows, indent=1))
        return
    if not rows:
        typer.echo("no IO Studio state yet: socbuilder io generate MODULE")
    for r in rows:
        typer.echo(f"{r['module']:<24} {r.get('rows', '?'):>4} records  saved {r.get('saved', '?')}  "
                   f"{r.get('error', '')}")


@io_app.command("generate")
def generate_cmd(targets: Annotated[list[str], typer.Argument(help="Instance path(s), or a module name (= all its instances).")],
                 ruleset: Annotated[list[str] | None, typer.Option("--ruleset", "-r", help="Extra ruleset file / builtin (repeatable).")] = None,
                 fill: Annotated[list[str] | None, typer.Option("--fill", help="COLUMN=VALUE for every unresolved cell of a column, e.g. WLEN=- (explicit).")] = None,
                 connectivity: Annotated[bool, typer.Option("--connectivity", help="Also propose NET / CONNECT / UPTO from the RTL connections (marked for review).")] = False,
                 project: ProjectOpt = None, db: DbOpt = None, as_json: JsonOpt = False) -> None:
    """A new .io definition from the RTL (ATTR / PORT) and the rules; everything else stays unresolved."""
    from socrtl.iostudio import studio as S
    from socrtl.services import io_service as IO

    model, pf = _ctx(project, db)
    st = _errors(lambda: S.generate(model, _instances(model, targets), _rulesets(ruleset)))
    if connectivity:
        S.propose_connectivity(model, st)
    for f in fill or []:
        col, _, val = f.partition("=")
        if not val:
            raise _fail(f"--fill {f}: COLUMN=VALUE")
        S.fill_column(st, col, val)
    p = IO.save_state(pf, st)
    _print_summary(st, as_json)
    if not as_json:
        typer.echo(f"state: {p}")


@io_app.command("load")
def load_cmd(file: Annotated[Path, typer.Argument(help="An existing .io file.")],
             targets: Annotated[list[str], typer.Argument(help="Instance path(s) or module name it describes.")],
             ruleset: Annotated[list[str] | None, typer.Option("--ruleset", "-r", help="Extra ruleset file / builtin.")] = None,
             project: ProjectOpt = None, db: DbOpt = None, as_json: JsonOpt = False) -> None:
    """Open an existing .io as the baseline (kept byte-exact) and compare it with the RTL."""
    from socrtl.iostudio import studio as S
    from socrtl.services import io_service as IO

    model, pf = _ctx(project, db)
    if not file.is_file():
        raise _fail(f"no file {file}")
    st = _errors(lambda: S.load_io(model, _instances(model, targets), file.read_text(encoding="utf-8"), str(file)))
    if ruleset:
        st["rulesets"] = _rulesets(ruleset)
        S.apply_rules(st)
    IO.save_state(pf, st)
    _print_summary(st, as_json)
    if not as_json:
        _print_compare(S.compare(model, st))


def _print_compare(diffs) -> None:
    rest = [d for d in diffs if d["kind"] != "unchanged"]
    typer.echo(f"{sum(1 for d in diffs if d['kind'] == 'unchanged')} port(s) match the RTL, {len(rest)} difference(s)")
    for d in rest:
        typer.echo(f"  {d['kind']:<10} {d['message']}")


@io_app.command("compare")
def compare_cmd(module: str, accept: Annotated[list[str] | None, typer.Option("--accept", help="KIND:PORT to accept (added / removed / rename? / range), repeatable.")] = None,
                project: ProjectOpt = None, db: DbOpt = None, as_json: JsonOpt = False) -> None:
    """Differences between the RTL, the loaded .io and the edits; --accept applies chosen ones."""
    from socrtl.iostudio import studio as S
    from socrtl.services import io_service as IO

    model, pf = _ctx(project, db)
    st = _state(model, pf, module)
    for a in accept or []:
        kind, _, port = a.partition(":")
        d = next((x for x in S.compare(model, st) if x["kind"] == kind and x.get("port") == port), None)
        if d is None:
            raise _fail(f"--accept {a}: no such difference (see 'io compare {module}')")
        typer.echo(_errors(lambda d=d: S.resolve(model, st, d, True)))
    if accept:
        IO.save_state(pf, st)
    diffs = S.compare(model, st)
    if as_json:
        typer.echo(json.dumps(diffs, indent=1, default=str))
    else:
        _print_compare(diffs)


@io_app.command("set")
def set_cmd(module: str, port: str, column: str, value: str,
            reason: Annotated[str, typer.Option("--reason", help="Why (kept as the cell's note).")] = "",
            project: ProjectOpt = None, db: DbOpt = None) -> None:
    """Set one cell (a user decision: never replaced by rules or connectivity)."""
    from socrtl.iostudio import studio as S
    from socrtl.services import io_service as IO

    model, pf = _ctx(project, db)
    st = _state(model, pf, module)
    _errors(lambda: S.set_cell(st, port, column, value, reason))
    IO.save_state(pf, st)
    typer.echo(f"{port} {column} = {value}")


@io_app.command("fill")
def fill_cmd(module: str, column: str, value: str,
             all_cells: Annotated[bool, typer.Option("--all", help="Every cell of the column, not only unresolved ones.")] = False,
             project: ProjectOpt = None, db: DbOpt = None) -> None:
    """Fill a column (e.g. '-') - the explicit action; export never writes '-' by itself."""
    from socrtl.iostudio import studio as S
    from socrtl.services import io_service as IO

    model, pf = _ctx(project, db)
    st = _state(model, pf, module)
    n = _errors(lambda: S.run_op(st, {"op": "fill", "column": column, "value": value, "only_unresolved": not all_cells}))
    IO.save_state(pf, st)
    typer.echo(f"{column}: {n} cell(s) set to {value}")


@io_app.command("boundary")
def boundary_cmd(module: str, path: str,
                 kind: Annotated[str, typer.Argument(help="ordinary, repeated, multi, layout, custom, or none (remove). multi needs its instance names: io level --copies.")],
                 project: ProjectOpt = None, db: DbOpt = None) -> None:
    """Mark an enclosing instance as an IO boundary (annotation only: the RTL is not changed)."""
    from socrtl.iostudio import studio as S
    from socrtl.services import io_service as IO

    model, pf = _ctx(project, db)
    st = _state(model, pf, module)
    if not path.startswith("v:") and path not in {i.path for i in model.instances}:
        raise _fail(f"no instance {path}")
    _errors(lambda: S.set_boundary(st, path, kind))
    S.apply_rules(st)
    IO.save_state(pf, st)
    typer.echo(f"{path}: {kind}")


def _print_structure(st) -> None:
    from socrtl.iostudio import studio as S

    v = S.structure_view(st)
    typer.echo(f"{v['module']}: {v['mode']} structure, ports from {v['prototype']}")
    for i, lv in enumerate(v["levels"], start=1):
        where = lv["rtl"] or "virtual"
        cp = f" x{len(lv['copies'])} ({' '.join(lv['copies'])})" if lv["copies"] else ""
        typer.echo(f"  {i}. {lv['name']:<20} {lv['kind']:<9}{cp}  [{where}]  -> {lv['columns']}")
    typer.echo(f"  module instances ({len(v['instances'])}): " + ", ".join(i["suffix"] for i in v["instances"])
               + ("  -> NET / CONNECT" if len(v["instances"]) == 1 else "  -> NET_<instance> / CONNECT_<instance>"))
    for lv in v["levels"]:
        if lv.get("column_names"):
            typer.echo(f"  {lv['name']}: " + " ".join(lv["column_names"]))


@io_app.command("structure")
def structure_cmd(module: str,
                  file: Annotated[Path | None, typer.Option("--file", "-f", help="Set the structure from a YAML / JSON file "
                                                            "(mode, levels: [{name, kind, copies, rtl}], module_names).")] = None,
                  mode: Annotated[str | None, typer.Option("--mode", help="Switch to rtl or virtual.")] = None,
                  names: Annotated[str | None, typer.Option("--names", help="The module's instance names, comma-separated "
                                                            "(virtual mode: its instances; RTL mode: copies of it that are "
                                                            "not in the RTL yet; '-' = none).")] = None,
                  instances: Annotated[str | None, typer.Option("--instances", help="RTL mode: the real instances of the "
                                                                "module the .io covers, comma-separated.")] = None,
                  as_json: JsonOpt = False, project: ProjectOpt = None, db: DbOpt = None) -> None:
    """Show or set the IO structure around the module (real parents + virtual levels, or a virtual one of your own)."""
    import yaml

    from socrtl.iostudio import studio as S
    from socrtl.services import io_service as IO

    model, pf = _ctx(project, db)
    st = _state(model, pf, module)
    new = None
    if instances:
        _errors(lambda: S.set_real_instances(model, st, _instances(model, [x.strip() for x in instances.split(",")])))
        new = dict(S.structure(st))
    if file:
        new = yaml.safe_load(file.read_text(encoding="utf-8"))
    elif mode or names:
        new = dict(S.structure(st))
        if mode == "rtl" and new["mode"] != "rtl":
            st["structure"] = None
            new = dict(S.default_structure(st))
        elif mode:
            new["mode"] = mode
            if mode == "virtual":
                new["levels"] = [{**lv, "rtl": None} for lv in new["levels"]]
        if names:
            new["module_names"] = [] if names.strip() == "-" else [n.strip() for n in names.split(",")]
        elif new["mode"] == "virtual" and not new.get("module_names"):
            new["module_names"] = [S.proto(st).rsplit(".", 1)[-1].replace("[", "_").replace("]", "").strip("_")]
    if new is not None:
        _errors(lambda: S.set_structure(st, new))
        S.apply_rules(st)
        IO.save_state(pf, st)
    if as_json:
        typer.echo(json.dumps(S.structure_view(st), indent=1))
    else:
        _print_structure(st)


@io_app.command("level")
def level_cmd(module: str, name: str,
              kind: Annotated[str | None, typer.Option("--kind", help="none, ordinary, repeated, multi (several instances, not repeated: NET_<instance>), layout or custom.")] = None,
              copies: Annotated[str | None, typer.Option("--copies", help="Copies of a repeated level / instance names of a multi level, comma-separated "
                                                         "(g0,g1,g2,g3) or a count with a prefix (4:g -> g0..g3).")] = None,
              at: Annotated[int | None, typer.Option("--at", help="Insert a new virtual level at this position "
                                                     "(1 = innermost; default: outermost).")] = None,
              rename: Annotated[str | None, typer.Option("--rename", help="New name (virtual levels).")] = None,
              remove: Annotated[bool, typer.Option("--remove", help="Remove this virtual level.")] = False,
              project: ProjectOpt = None, db: DbOpt = None) -> None:
    """Add, change or remove one level of the IO structure. A name that is not a level yet adds a virtual one."""
    import copy as _copy

    from socrtl.iostudio import studio as S
    from socrtl.services import io_service as IO

    model, pf = _ctx(project, db)
    st = _state(model, pf, module)
    new = _copy.deepcopy(S.structure(st))
    lv = next((x for x in new["levels"] if name in (x["name"], x["id"])), None)
    if remove:
        if lv is None:
            raise _fail(f"{name} is not a level")
        if lv["rtl"]:
            raise _fail(f"{name} is a real parent: set --kind none instead of removing it")
        new["levels"].remove(lv)
    else:
        if lv is None:
            lv = {"name": name, "kind": "none", "copies": [], "rtl": None}
            new["levels"].insert(len(new["levels"]) if at is None else max(0, at - 1), lv)
        if kind:
            lv["kind"] = kind
        if copies:
            if ":" in copies and copies.split(":")[0].isdigit():
                n, pre = copies.split(":", 1)
                lv["copies"] = [f"{pre}{i}" for i in range(int(n))]
            else:
                lv["copies"] = [c.strip() for c in copies.split(",")]
        if rename:
            if lv.get("rtl"):
                raise _fail(f"{name} is a real parent: its name comes from the RTL")
            lv["name"] = rename
    _errors(lambda: S.set_structure(st, new))
    S.apply_rules(st)
    IO.save_state(pf, st)
    _print_structure(st)


@io_app.command("links")
def links_cmd(module: str,
              status: Annotated[str | None, typer.Option("--status", help="Only ports with this status: peers, parent, "
                                                         "tied, open, floating, undriven, unloaded, partial, slices, logic, "
                                                         "peers-up, top, open-up, tied-up.")] = None,
              trace: Annotated[bool, typer.Option("--trace", help="Every level outward, to where each signal ends.")] = False,
              peer: Annotated[str | None, typer.Option("--peer", help="Only ports connected to an instance / port matching "
                                                       "this regular expression (e.g. u_cpu, 'u_dma.*irq').")] = None,
              any_level: Annotated[bool, typer.Option("--any-level", help="--peer: at any level outward (default: in the "
                                                      "parent).")] = False,
              instance: Annotated[str | None, typer.Option("--instance", help="A real instance (default: the one the "
                                                           "ports come from).")] = None,
              as_json: JsonOpt = False, project: ProjectOpt = None, db: DbOpt = None) -> None:
    """What each port is connected to in the real design: other instances, the parent's port, a constant, nothing."""
    from socrtl.iostudio import studio as S

    model, pf = _ctx(project, db)
    st = _state(model, pf, module)
    rows = _errors(lambda: S.port_links(model, instance or S.proto(st)))
    if status:
        rows = [r for r in rows if status in r["status"]]
    if peer:
        import re as _re

        try:
            prx = _re.compile(peer)
        except _re.error as exc:
            raise _fail(f"--peer: {exc}") from None
        rows = [r for r in rows if S.peer_match(r, prx, any_level)]
    if as_json:
        typer.echo(json.dumps(rows, indent=1))
        return
    for r in rows:
        peers = ", ".join(f"{p.get('rel', p['instance'])}.{p['port']}" for p in r["peers"])
        extra = "; ".join(x for x in (f"net {r['net']}" if r["net"] else "", f"parent port {r['parent_port']}"
                                      if r["parent_port"] else "", f"tied {r['tied']}" if r["tied"] else "",
                                      f"peers {peers}" if peers else "") if x)
        typer.echo(f"{r['port']:<24} {r['direction']:<7} {','.join(r['status']):<20} {extra}"
                   + (f"  => {'; '.join(r['ends'])}" if r.get("ends") else ""))
        if trace:
            for h in r.get("trace", []):
                pe = ", ".join(f"{p.get('rel', p['instance'])}.{p['port']}" for p in h["peers"])
                typer.echo(f"    L{h['level']} {h['instance']}.{h['port']}: " + ("top-level pin" if "top" in h["status"] else
                           f"in {h['scope']} net {h['net'] or '-'} [{','.join(h['status'])}]"
                           + (f" -> port {h['parent_port']}" if h["parent_port"] else "")
                           + (f" tied {h['tied']}" if h["tied"] else "") + (f" peers {pe}" if pe else "")))


@io_app.command("reach")
def reach_cmd(module: str,
              level: Annotated[int | None, typer.Option("--level", "-l", help="Set the reach: 1 = stays inside the first IO "
                                                        "boundary, 2 = inside the next one, ... (see the list).")] = None,
              match: Annotated[str | None, typer.Option("--match", "-m", help="Signals: regular expression on the port name.")] = None,
              ports: Annotated[str | None, typer.Option("--ports", help="Signals: PORTs, comma-separated.")] = None,
              rtl: Annotated[bool, typer.Option("--rtl", help="Set each selected signal to its reach in the real design.")] = False,
              project: ProjectOpt = None, db: DbOpt = None) -> None:
    """How far signals reach through the IO boundaries: show it (levels, the real design, yours) or set it (UPTO /
    HIUPTO follow; then fill the columns it lists)."""
    import re as _re

    from socrtl.iostudio import studio as S
    from socrtl.services import io_service as IO

    model, pf = _ctx(project, db)
    st = _state(model, pf, module)
    levels = S.reach_levels(st)
    real = _errors(lambda: S.rtl_reach(model, st))
    sel = [r["port"] for r in st["rows"] if (not match or _re.search(match, F_name(r["port"])))
           and (not ports or r["port"] in [p.strip() for p in ports.split(",")])]
    if level is not None or rtl:
        if not (match or ports):
            raise _fail("select the signals: --match REGEX or --ports P,...")
        groups: dict[int, list[str]] = {}
        for p in sel:
            k = (real.get(F_name(p)) or {}).get("level", 1) if rtl else level
            groups.setdefault(int(k), []).append(p)
        for k, ps in sorted(groups.items()):
            if match and not ports and not rtl:   # a regex selection: recorded, an IO recipe replays it
                res = _errors(lambda: S.run_op(st, {"op": "reach", "level": k, "match": match}))
            else:
                res = _errors(lambda: S.set_reach(st, ps, k))
            typer.echo(f"level {k}: {len(ps)} signal(s); fill: {' '.join(res['fill']) or '-'}"
                       + (f"; {res['top']} TOP record(s)" if res["top"] else ""))
        IO.save_state(pf, st)
        return
    for lv in levels:
        typer.echo(f"  {lv['label']}  -> fill {' '.join(_fill_names(st, lv['fill']))}" + (f"; TOP list: {', '.join(lv['top'])}" if lv["top"] else ""))
    for r in st["rows"]:
        if sel and r["port"] not in sel:
            continue
        x = real.get(F_name(r["port"])) or {}
        typer.echo(f"{r['port']:<24} RTL: {x.get('level', '?')}{'' if x.get('exact', True) else '+?'} ({x.get('how', '')})"
                   f"   set: {r.get('reach') or '-'}")


def F_name(port: str) -> str:  # noqa: N802 - the port name of a PORT
    return port.split("[")[0]


def _fill_names(st, base):
    from socrtl.iostudio import studio as S

    return S._fill_cols(st, base)


@io_app.command("bulk")
def bulk_cmd(module: str,
             columns: Annotated[str, typer.Option("--columns", "-c", help="Columns, comma-separated (NET_inst1_g0,CONNECT).")],
             template: Annotated[str, typer.Option("--template", "-t", help="A value or template: {name} {port} {msb} "
                                                   "{lsb} {width} {dir} {suffix} {inst} {copies} {net} {parent_port} "
                                                   "and regex groups {1} {2} ...")],
             match: Annotated[str | None, typer.Option("--match", "-m", help="Regular expression on the port name.")] = None,
             ports: Annotated[str | None, typer.Option("--ports", help="Records (PORT), comma-separated.")] = None,
             only_empty: Annotated[bool, typer.Option("--only-empty", help="Keep cells that have a value.")] = False,
             project: ProjectOpt = None, db: DbOpt = None) -> None:
    """Fill one or more columns of the selected records (regex and / or a port list) from a template."""
    from socrtl.iostudio import studio as S
    from socrtl.services import io_service as IO

    model, pf = _ctx(project, db)
    st = _state(model, pf, module)
    links = S.port_links(model, S.proto(st)) if any(f in template for f in ("{net}", "{parent_port}", "{top_pin}")) \
        else None
    cols = [c.strip() for c in columns.split(",")]
    if match and not ports:      # a regex selection: recorded, an IO recipe replays it on the next delivery
        n = _errors(lambda: S.run_op(st, {"op": "bulk", "columns": cols, "template": template, "match": match,
                                          **({"only_empty": True} if only_empty else {})}, links))
    else:
        n = _errors(lambda: S.bulk_set(st, cols, template, [p.strip() for p in ports.split(",")] if ports else None,
                                       match, only_empty, links))
    IO.save_state(pf, st)
    typer.echo(f"{n} cell(s) set")


@io_app.command("connectivity")
def connectivity_cmd(module: str,
                     handoff: Annotated[str | None, typer.Option("--handoff", help="Also write the TOP list: csv or md.")] = None,
                     project: ProjectOpt = None, db: DbOpt = None) -> None:
    """Propose NET / CONNECT / UPTO (and HINET / HIUPTO / HIHINET at repeated boundaries) from the RTL; one TOP record per
    boundary beyond HIHINET. Proposals are marked for review; user edits stay."""
    from socrtl.iostudio import studio as S
    from socrtl.services import io_service as IO

    model, pf = _ctx(project, db)
    st = _state(model, pf, module)
    res = _errors(lambda: S.propose_connectivity(model, st))
    IO.save_state(pf, st)
    n = sum(1 for r in st["rows"] for c in r["cells"].values() if c["source"] == "connectivity")
    typer.echo(f"{n} cell(s) proposed from the connectivity (review them: 'io accept {module}'); "
               f"{len(res['handoff'])} TOP record(s)")
    if handoff:
        typer.echo(f"TOP list: {_errors(lambda: IO.write_handoff(pf, st, handoff))}")


@io_app.command("accept")
def accept_cmd(module: str, column: Annotated[str | None, typer.Option("--column", help="Only this column.")] = None,
               project: ProjectOpt = None, db: DbOpt = None) -> None:
    """Mark proposed values as reviewed."""
    from socrtl.iostudio import studio as S
    from socrtl.services import io_service as IO

    model, pf = _ctx(project, db)
    st = _state(model, pf, module)
    n = S.accept_proposed(st, column)
    IO.save_state(pf, st)
    typer.echo(f"{n} proposed value(s) reviewed")


@io_app.command("validate")
def validate_cmd(module: str, project: ProjectOpt = None, db: DbOpt = None, as_json: JsonOpt = False) -> None:
    """The six validation layers (syntax, RTL coverage, column grammar, hierarchy, TOP handoff, official checkers).
    Exit 1 on an error. Unknown grammar is reported Unverified, never passed."""
    from socrtl.iostudio import studio as S

    model, pf = _ctx(project, db)
    st = _state(model, pf, module)
    v = S.validate(model, st)
    if as_json:
        typer.echo(json.dumps(v, indent=1))
    else:
        for f in v["findings"]:
            if f["severity"] != "unverified" or f["layer"] == 6:
                where = " ".join(x for x in (f["row"], f["column"]) if x)
                typer.echo(f"L{f['layer']} {f['severity']:<10} {where:<28} {f['message']}")
        c = v["counts"]
        typer.echo(f"{'OK' if v['ok'] else 'FAILED'}: {c['error']} error(s), {c['warning']} warning(s), "
                   f"{c['unverified']} unverified")
    if not v["ok"]:
        raise typer.Exit(1)


@io_app.command("export")
def export_cmd(module: str, out: Annotated[str, typer.Option("--out", "-o", help="File (default io/<module>.io).")] = "",
               dry_run: Annotated[bool, typer.Option("--dry-run", help="Only show the diff.")] = False,
               overwrite: Annotated[bool, typer.Option("--overwrite", help="Replace an existing file.")] = False,
               project: ProjectOpt = None, db: DbOpt = None) -> None:
    """Write the .io (unchanged records keep their original lines); shows the diff, an existing file needs --overwrite."""
    from socrtl.services import io_service as IO

    model, pf = _ctx(project, db)
    st = _state(model, pf, module)
    r = _errors(lambda: IO.write_io(pf, st, out, overwrite=overwrite, dry_run=dry_run))
    typer.echo(r["diff"].rstrip())
    typer.echo(f"{'written' if r['written'] else 'unchanged' if not r['changed'] else 'not written'}: {r['path']}")


@io_app.command("recipe-save")
def recipe_save_cmd(module: str, name: str, description: Annotated[str, typer.Option("--description", "-d")] = "",
                    overwrite: Annotated[bool, typer.Option("--overwrite")] = False,
                    project: ProjectOpt = None, db: DbOpt = None) -> None:
    """Save the session's decisions (rulesets, columns, boundaries, suffixes, cell values) as recipes/io/NAME.yaml."""
    from socrtl.services import io_service as IO

    model, pf = _ctx(project, db)
    st = _state(model, pf, module)
    p = _errors(lambda: IO.save_recipe(pf, IO.capture(st, name, description), overwrite))
    typer.echo(f"saved {p}")


@io_app.command("recipe-run")
def recipe_run_cmd(name: Annotated[str, typer.Argument(help="IO recipe name or a .yaml path.")],
                   dry_run: Annotated[bool, typer.Option("--dry-run", help="Only preview.")] = False,
                   project: ProjectOpt = None, db: DbOpt = None, as_json: JsonOpt = False) -> None:
    """Re-apply an IO recipe on the current design: applied / already so / stale per decision (stale = not applied)."""
    from socrtl.services import io_service as IO

    model, pf = _ctx(project, db)
    r = _errors(lambda: IO.load_recipe(pf, name))
    pv = _errors(lambda: IO.preview_recipe(model, r))
    if as_json:
        typer.echo(json.dumps({"items": pv["items"], "counts": pv["counts"]}, indent=1))
    else:
        for i in pv["items"]:
            if i["status"] != "same":
                typer.echo(f"  {i['status']:<8} {i['target']:<32} {i['message']}")
        typer.echo(f"{pv['counts']['applied']} applied, {pv['counts']['same']} already so, {pv['counts']['stale']} stale")
    if not dry_run:
        typer.echo(f"state: {IO.save_state(pf, pv['state'])}")


@io_app.command("vsys")
def vsys_cmd(name: Annotated[str | None, typer.Argument(help="A virtual system (io/NAME.vsys.yaml); none: list them.")] = None,
             save: Annotated[Path | None, typer.Option("--save", help="Check and store this YAML as io/<its name>.vsys.yaml.")] = None,
             derive: Annotated[bool, typer.Option("--derive", help="Build one IO Studio state per module.")] = False,
             dry_run: Annotated[bool, typer.Option("--dry-run", help="With --derive: only show what it would give.")] = False,
             overwrite: Annotated[bool, typer.Option("--overwrite", help="Replace existing files / working states.")] = False,
             module: Annotated[list[str] | None, typer.Option("--module", help="With --derive: only this module (repeatable).")] = None,
             inherit_all: Annotated[bool, typer.Option("--inherit-all", help="With --new-project: start from the WHOLE current design (default: from scratch, only what the draft uses).")] = False,
             new_project: Annotated[Path | None, typer.Option("--new-project", help="With --wrappers: ALSO write a NEW project (wrappers + the real modules + IP files + filelist + project.yaml) into this folder; never overwrites a project.yaml.")] = None,
             wrappers: Annotated[bool, typer.Option("--wrappers", help="Generate real .sv wrapper modules (one per virtual level) as a validated change set; with --dry-run only print them.")] = False,
             prefix: Annotated[str | None, typer.Option("--prefix", help="With --wrappers: module name prefix (default <system>_).")] = None,
             directory: Annotated[str | None, typer.Option("--directory", help="With --wrappers: folder of the new files (default rtl/vsys_<system>).")] = None,
             out: Annotated[Path | None, typer.Option("--out", help="With --wrappers: change set folder (default: inside the output run, out/out_<system>_rtl_<time>/changes/).")] = None,

             project: ProjectOpt = None, db: DbOpt = None) -> None:
    """Virtual systems: several instances in a virtual hierarchy of your own; --derive builds the .io state of each
    module (structure = its virtual levels; reach / UPTO / HI* / NET from the connections between the instances)."""
    import yaml as _yaml

    from socrtl.iostudio import vsystem as V
    from socrtl.services import io_service as IO

    model, pf = _ctx(project, db)
    if save is not None:
        spec = _yaml.safe_load(save.read_text(encoding="utf-8"))
        r = _errors(lambda: IO.save_vsys(model, pf, spec, overwrite))
        typer.echo(f"saved {r['file']}")
        name = r["name"]
    if name is None:
        for r in IO.list_vsys(pf):
            typer.echo(f"{r['name']:<24} {r.get('members', '?'):>3} instance(s) {r.get('levels', '?'):>3} level(s)  "
                       f"{r.get('error') or r.get('description', '')}")
        return
    spec = _errors(lambda: IO.load_vsys(pf, name))
    if wrappers:
        from socrtl.iostudio import vwrap as W
        from socrtl.apps.cli.edit import run_operations

        try:
            from socrtl.services.ip_service import IPCatalog
            from socrtl.services.project_service import load_project

            res = W.generate(model, spec, prefix, directory, catalog=IPCatalog.scan(list(load_project(pf).ip_catalogs)))
        except (W.WrapError, V.VsysError) as exc:
            raise _fail(str(exc)) from exc
        for w in res["warnings"]:
            typer.echo(f"warning: {w}")
        if new_project is not None:
            from socrtl.apps.cli.dbpath import resolve_db
            from socrtl.iostudio import vproject as P
            from socrtl.services.export_service import load_context

            m2, g2 = load_context(resolve_db(db), None, pf)
            try:
                r2 = P.write_project(m2, g2, spec, res, new_project, validate=not dry_run, inherit=inherit_all)
            except W.WrapError as exc:
                raise _fail(str(exc)) from exc
            typer.echo(f"new project: {r2['project']} (top {r2['top']}, {len(r2['files'])} source file(s)); "
                       f"builds: {(r2.get('validation') or {}).get('status', 'not checked')}")
            for e in (r2.get("validation") or {}).get("errors", []):
                typer.echo(f"  error: {e}")
            return
        if dry_run:
            for f in res["files"]:
                typer.echo(f"// ---- {f['path']}\n{f['text']}")
            return
        from socrtl.services import outputs as OUT

        run = OUT.run_dir(pf.parent, None, f"{res['name']}_rtl", snapshot=model.snapshot_id)
        folder = W.write_run(res, OUT.part(run, "rtl"))
        OUT.record(run, "rtl", folder, res["name"])
        typer.echo(f"{len(res['files'])} wrapper module(s), top {res['root']}, written to {folder}/ (filelist: rtl.f)")
        cdir = out or OUT.part(run, "changes", f"{res['name']}_rtl")
        from pydantic import TypeAdapter

        from socrtl.services.transformation_service import Operation

        ops = [TypeAdapter(Operation).validate_python(o) for o in W.operations(res)]
        run_operations(ops, db, None, project, cdir, False, False)
        # History / revert read <db folder>/changes/<plan id>: keep a copy there too (the run folder keeps its own)
        import json as _json
        import shutil as _shutil

        from socrtl.apps.cli.dbpath import resolve_db

        pid = _json.loads((cdir / "change-plan.json").read_text(encoding="utf-8")).get("plan_id")
        if pid:
            dest = resolve_db(db).resolve().parent / "changes" / pid
            if not dest.exists():
                _shutil.copytree(cdir, dest)
            typer.echo(f"change set {pid}: {dest}")
        typer.echo("apply it with: socbuilder apply <that change set> --yes")
        return
    if not derive:
        try:
            sm = V.summary(model, spec)
        except V.VsysError as exc:
            raise _fail(str(exc)) from exc
        for m, c in sm["chains"].items():
            typer.echo(f"{m}: {' < '.join(c)}")
        for g in sm["modules"]:
            typer.echo(f"module {g['module']}: {len(g['instances'])} instance(s)" + (f"  REFUSED: {g['error']}" if g["error"] else ""))
        typer.echo(f"{len(sm['connections'])} connection(s) between the instances")
        return
    res = _errors(lambda: IO.derive_vsys(model, pf, spec, overwrite, dry_run, module or None))
    for r in res["modules"]:
        c = r.get("counts") or {}
        typer.echo(f"{r['module']:<20} {r['status']:<10} " + (r.get("error") or
                   f"{c.get('reach', 0)} reach set, {c.get('outside', 0)} outside only, {c.get('conflict', 0)} conflict(s)"))


@io_app.command("recipe-show")
def recipe_show_cmd(name: Annotated[str, typer.Argument(help="IO recipe name or a .yaml path.")],
                    text: Annotated[bool, typer.Option("--text", help="Print the recipe file as it is.")] = False,
                    project: ProjectOpt = None, db: DbOpt = None) -> None:
    """An IO recipe: its parts in words (operations replayed by regex, edits, ...); --text: the file as it is."""
    from socrtl.services import io_service as IO

    _, pf = _ctx(project, db)
    d = _errors(lambda: IO.recipe_detail(pf, name))
    if text:
        typer.echo(d["text"].rstrip("\n"))
        return
    typer.echo(f"{d['name']} (module {d['module']}): {d['description']}  ({d['file']})")
    typer.echo(f"rulesets: {', '.join(str(x) for x in d['rulesets']) or '-'}")
    typer.echo(f"structure: {' / '.join(d['levels']) or '-'}")
    for o in d["operations"]:
        typer.echo(f"  replayed: {o['text']}")
    typer.echo(f"{d['edits']} per-cell decision(s), {d['handoff']} TOP record(s)")


@io_app.command("recipes")
def recipes_cmd(project: ProjectOpt = None, db: DbOpt = None) -> None:
    """IO recipes of this project (recipes/io/*.yaml)."""
    from socrtl.services import io_service as IO

    _, pf = _ctx(project, db)
    for r in IO.list_recipes(pf):
        typer.echo(f"{r['name']:<24} {r.get('module', ''):<20} {r.get('edits', '?'):>4} decisions  "
                   f"{r.get('error') or r.get('description', '')}")


@io_app.command("handoff")
def handoff_cmd(module: str, fmt: Annotated[str, typer.Option("--format", help="csv or md")] = "csv",
                out: Annotated[str, typer.Option("--out", "-o")] = "", project: ProjectOpt = None, db: DbOpt = None) -> None:
    """Write the TOP manual-support list (crossings beyond HIHINET) as CSV or Markdown."""
    from socrtl.services import io_service as IO

    model, pf = _ctx(project, db)
    st = _state(model, pf, module)
    typer.echo(_errors(lambda: IO.write_handoff(pf, st, fmt, out)))
