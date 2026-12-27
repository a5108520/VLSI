"""Equivalence check of the modules that changed since a baseline build (SystemVerilog and VHDL).

For every module whose RTL changed since the baseline (the first build, or ``since``), inside ``scope`` (an instance path;
default the whole design), the module BEFORE (gold) and NOW (gate) are compared by Yosys (``yowasp-yosys``: Yosys as
WebAssembly, installed with SoC Builder) with ``equiv_make`` / ``equiv_simple`` / ``equiv_induct``:

* each changed module is checked on its own, with ALL its sub-instances as black boxes (ports only). A changed child is
  checked in its own run, so the language of the children never matters and an unchanged subtree costs nothing;
* SystemVerilog / Verilog: read by ``read_slang`` (the slang parser SoC Builder uses) with ``--blackboxed-module`` for the
  children, whose ports come from a stub SoC Builder writes from the elaborated design (per-instance widths, keyed by
  the instance's parameters);
* VHDL: GHDL's synthesizer (inside libghdl, :mod:`socrtl.workers.ghdl_synth`) writes the entity as a Verilog netlist;
  its generated net names (``n123``) are hidden so that only real names are paired; children are black boxes;
* a module is checked once per distinct parameter set of its instances in the scope.

Verdicts (never guessed):

* EQUIVALENT - every output, register and black-box input that has the same name on both sides is proven equal (for
  all inputs, by induction);
* NOT PROVEN - some could not be proven equal (listed): a real difference, or a change the check cannot see through
  (e.g. renamed / re-encoded registers);
* INTERFACE CHANGED - the module's ports differ (listed): intended for a connect / add port;
* NOT CHECKED - with the reason (no earlier copy of the file, an interface / unpacked port, GHDL or slang refused it,
  ...).

The sources are copied into a local temporary folder first (both sides): the WebAssembly Yosys cannot read network
shares. Results go to ``reports/equiv/equiv_<scope>_<YYYY-MM-DD_HHMM>/`` (README.txt, equiv.yaml, logs/ with each
Yosys script and log). Nothing in the project is changed.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

import socrtl

EQUIVALENT, NOT_PROVEN, INTERFACE_CHANGED, NOT_CHECKED = "EQUIVALENT", "NOT PROVEN", "INTERFACE CHANGED", "NOT CHECKED"
MODULE_KINDS = {"SV_MODULE", "VHDL_ENTITY"}
MAX_SPECIALIZATIONS = 4


class EquivError(ValueError):
    pass


def available() -> str | None:
    """None when the check can run, else why not."""
    try:
        import yowasp_yosys  # noqa: F401
    except ImportError:
        return "the equivalence check needs yowasp-yosys (pip install yowasp-yosys; it is part of the Windows and Linux installers)"
    return None


@dataclass
class ModuleCheck:
    module: str
    language: str
    verdict: str
    reason: str = ""
    params: dict[str, str] = field(default_factory=dict)
    instances: list[str] = field(default_factory=list)
    black_boxes: list[str] = field(default_factory=list)
    differences: list[str] = field(default_factory=list)
    proven: int = 0
    unproven: int = 0
    seconds: float = 0.0
    log: str | None = None


# ------------------------------------------------------------------------------------------------- yosys
def _run_cancellable(cmd: list[str], cwd: Path | None, timeout_s: int, env: dict[str, str] | None = None,
                     cancel: threading.Event | None = None) -> tuple[int, str, str, bool, bool]:
    """Run subprocess, polling ``cancel`` and ``timeout_s``. Returns (rc, stdout, stderr, timed_out, cancelled)."""
    p = subprocess.Popen(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)
    deadline = time.monotonic() + timeout_s
    while True:
        if cancel is not None and cancel.is_set():
            p.terminate()
            try:
                out, err = p.communicate(timeout=3)
            except subprocess.TimeoutExpired:
                p.kill()
                out, err = p.communicate()
            return 130, out or "", err or "", False, True
        rem = deadline - time.monotonic()
        if rem <= 0:
            p.terminate()
            try:
                out, err = p.communicate(timeout=3)
            except subprocess.TimeoutExpired:
                p.kill()
                out, err = p.communicate()
            return 124, out or "", err or "", True, False
        try:
            out, err = p.communicate(timeout=min(0.25, rem))
            return p.returncode, out or "", err or "", False, False
        except subprocess.TimeoutExpired:
            continue


def run_yosys(script: str, work: Path, name: str, timeout_s: int,
              cancel: threading.Event | None = None) -> tuple[int, str]:
    """Run a Yosys script (WebAssembly, in its own process). Returns (exit code, log text)."""
    ys, log = work / f"{name}.ys", work / f"{name}.log"
    ys.write_text(script, encoding="utf-8")
    cmd = [sys.executable, "-c", "import sys; from yowasp_yosys import run_yosys; sys.exit(run_yosys(sys.argv[1:]))",
           "-q", "-l", log.name, "-s", ys.name]
    rc, stdout, stderr, timed_out, cancelled = _run_cancellable(cmd, work, timeout_s, cancel=cancel)
    text = log.read_text("utf-8", "replace") if log.is_file() else ""
    if cancelled:
        return 130, text + "\nERROR: cancelled"
    if timed_out:
        return 124, text + f"\nERROR: timed out after {timeout_s}s"
    if rc and "ERROR" not in text:
        text += "\n" + (stderr or stdout)
    return rc, text


def _q(p: str) -> str:
    return '"' + p.replace('"', '\\"') + '"'


# ------------------------------------------------------------------------------------------------- the two trees
class Trees:
    """Both designs as local files: ``gold`` = the baseline versions, ``gate`` = now. Same relative layout as the
    project (one common anchor folder), so includes and relative paths keep working."""

    def __init__(self, root: Path, paths: list[str], gold: Callable[[str], bytes | None], gate: Callable[[str], bytes | None]):
        norm = [os.path.normpath(p) for p in paths]
        try:
            self.anchor = os.path.commonpath(norm) if norm else str(root)
        except ValueError as exc:
            raise EquivError("the design's files are on different drives: cannot lay them out for the check") from exc
        if os.path.isfile(self.anchor):
            self.anchor = os.path.dirname(self.anchor)
        self.tmp = Path(tempfile.mkdtemp(prefix="socbuilder-equiv-"))
        self.missing: dict[str, set[str]] = {"gold": set(), "gate": set()}

        def put(side: str, fn: Callable[[str], bytes | None], p: str) -> None:
            data = fn(p)
            if data is None:
                self.missing[side].add(os.path.normpath(p))
                return
            dst = Path(self.map(side, p))
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(data)

        with ThreadPoolExecutor(16) as ex:
            list(ex.map(lambda p: put("gold", gold, p), paths))
            list(ex.map(lambda p: put("gate", gate, p), paths))

    def map(self, side: str, p: str | Path) -> str:
        rel = os.path.relpath(os.path.normpath(str(p)), self.anchor)
        return (self.tmp / side / rel).as_posix()

    def has(self, side: str, p: str | Path) -> bool:
        return os.path.normpath(str(p)) not in self.missing[side] and Path(self.map(side, p)).exists()

    def close(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)


# ------------------------------------------------------------------------------------------------- model helpers
class _M:
    """Indexes over one design model."""

    def __init__(self, m: Any):
        self.m = m
        self.defs = {d.id: d for d in m.definitions}
        self.by_name = {d.name: d for d in m.definitions if d.kind.value in MODULE_KINDS}
        self.regions = {r.id: r for r in m.regions}
        self.files = {f.id: f for f in m.files}
        self.inst = {i.path: i for i in m.instances}
        self.inst_id = {i.id: i for i in m.instances}
        self.ports: dict[str, list[Any]] = {}
        for p in m.ports:
            self.ports.setdefault(p.definition_id, []).append(p)
        self.eps = {e.path: e for e in m.endpoints if e.kind.value == "PORT"}
        self.data_types = {dt.id: dt for dt in getattr(m, "data_types", ())}
        self.children: dict[str, list[Any]] = {}
        for i in m.instances:
            if i.parent_id:
                self.children.setdefault(i.parent_id, []).append(i)

    def file_of(self, d: Any) -> Any | None:
        r = self.regions.get(d.region_id) if d.region_id else None
        return self.files.get(r.file_id) if r else None

    def text(self, d: Any, data: bytes | None) -> bytes | None:
        r = self.regions.get(d.region_id) if d.region_id else None
        return None if (r is None or data is None) else data[r.start_byte:r.end_byte]

    def port_sig(self, inst_path: str, d: Any) -> dict[str, tuple[str, int | None]]:
        return {p.name: (p.direction.value, (self.eps.get(f"{inst_path}.{p.name}") or p).width)
                for p in sorted(self.ports.get(d.id, []), key=lambda p: p.index)}


def _arch_files(mx: _M, entity: str) -> set[str]:
    """Files of a VHDL entity and of its architectures (an architecture change is a change of the entity)."""
    out = set()
    for d in mx.m.definitions:
        if d.kind.value in ("VHDL_ENTITY", "VHDL_ARCHITECTURE") and (d.name == entity or d.name.startswith(entity + "(")
                                                                      or d.name.endswith("." + entity)):
            f = mx.file_of(d)
            if f:
                out.add(f.rel_path)
    return out


# ------------------------------------------------------------------------------------------------- stubs
def _num(v: str) -> str | None:
    v = v.strip()
    return v if re.fullmatch(r"-?\d+", v) else None


_UNPACKED_INT_RE = re.compile(
    r"^(?:logic|bit|reg|wire)\s*(?:signed\s+|unsigned\s+)?"
    r"((?:\[\s*-?\d+\s*:\s*-?\d+\s*\])*)"
    r"\$"
    r"((?:\[\s*-?\d+\s*:\s*-?\d+\s*\])+)$"
)
_DIM_RE = re.compile(r"\[\s*(-?\d+)\s*:\s*(-?\d+)\s*\]")


def _unpacked_flat_width(type_text: str | None) -> int | None:
    """Flattened bit width of a fixed-size integral unpacked array (e.g. ``logic[7:0]$[0:1]`` -> 16), matching
    how Yosys ``read_slang`` lowers unpacked array ports on blackboxed modules. Returns None for anything else."""
    if not type_text:
        return None
    m = _UNPACKED_INT_RE.fullmatch(type_text.strip())
    if not m:
        return None
    total = 1
    for part in (m.group(1), m.group(2)):
        for a, b in _DIM_RE.findall(part):
            total *= abs(int(a) - int(b)) + 1
    return total if total > 0 else None


def stub_for(name: str, gx: _M, inst_paths: list[str], d: Any) -> tuple[str | None, str]:
    """A ports-only (* blackbox *) Verilog module for definition ``d`` instantiated at ``inst_paths``: each port's width
    per instance, chosen by the instance's parameter values. Returns (text, '') or (None, why not)."""
    ports = sorted(gx.ports.get(d.id, []), key=lambda p: p.index)
    if not ports:
        return None, f"black box {name}: no ports known"
    dts = getattr(gx, "data_types", {})
    combos: list[tuple[dict[str, str], dict[str, int]]] = []
    for path in inst_paths:
        i = gx.inst[path]
        widths = {}
        for p in ports:
            ep = gx.eps.get(f"{path}.{p.name}")
            if p.direction.value in ("interface", "ref") or (ep is not None and getattr(ep, "modport", None)):
                return None, (f"black box {name}: port {p.name} is an interface / ref port "
                              "(Yosys/slang does not support interface ports on blackbox instances)")
            w = (ep.width if ep is not None else None) or p.width
            if ep is not None and getattr(ep, "unpacked", None):
                if not w:
                    dt = dts.get(getattr(ep, "data_type_id", None))
                    ttext = dt.text if dt is not None else getattr(p, "type_text", None)
                    w = _unpacked_flat_width(ttext)
                if not w:
                    return None, f"black box {name}: port {p.name} is an unpacked array (flat width unknown)"
            if not w:
                return None, f"black box {name}: width of port {p.name} unknown"
            widths[p.name] = w
        combos.append((dict(i.parameter_values), widths))
    params = sorted({k for c, _ in combos for k in c})
    lines = [f"(* blackbox *) module {name}({', '.join(p.name for p in ports)});"]
    for k in params:
        lines.append(f"  parameter {k} = 0;")
    for p in ports:
        ws = [w[p.name] for _c, w in combos]
        if len(set(ws)) == 1:
            expr = str(ws[0])
        else:
            parts = []
            for c, w in combos:
                conds = []
                for k in params:
                    n = _num(c.get(k, ""))
                    if n is None:
                        return None, (f"black box {name}: port {p.name} has different widths and parameter {k} is not a "
                                      "plain number")
                    conds.append(f"({k} == {n})")
                parts.append(f"({' && '.join(conds) or '1'}) ? {w[p.name]} : ")
            expr = "".join(parts) + str(ws[0])
        d_kw = {"input": "input", "output": "output", "inout": "inout"}[p.direction.value]
        lines.append(f"  localparam integer W_{p.name} = {expr};")
        lines.append(f"  {d_kw} [W_{p.name}-1:0] {p.name};")
    lines.append("endmodule")
    return "\n".join(lines) + "\n", ""


# ------------------------------------------------------------------------------------------------- reading one side
def _sv_side(side: str, trees: Trees, proj: Any, top: str, params: dict[str, str], bboxes: list[str],
             work: Path) -> str:
    sv = [s for s in proj.sources if s.language.value in ("systemverilog", "verilog") and trees.has(side, s.path)]
    std = (proj.compiler.get("slang") or {}).get("language_version")
    lines = ["-j", "1", "--ignore-assertions", "--ignore-timing", "--top", top]
    if std:
        lines += ["--std", str(std)]
    for k, v in proj.defines.items():
        lines.append(f"-D{k}" + ("" if v is None else f"={v}"))
    for d in proj.include_dirs:
        lines += ["-I", _q(trees.map(side, d))]
    for d in proj.library_dirs:
        lines += ["-y", _q(trees.map(side, d))]
    for e in proj.library_exts:
        lines += ["-Y", e if e.startswith(".") else "." + e]
    for f in proj.library_files:
        if trees.has(side, f):
            lines += ["-v", _q(trees.map(side, f))]
    for k, v in params.items():
        lines.append(f"-G{k}={v}")
    for b in bboxes:
        lines += ["--blackboxed-module", b]
    lines += [_q(trees.map(side, s.path)) for s in sv]
    (work / f"{side}.f").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return (f"log @@read {side}\ndesign -reset\n" + ("read_verilog -lib stubs.v\n" if bboxes else "")
            + f"read_slang -f {side}.f\nhierarchy -top {top}\nproc\nopt_clean\nrename {top} {side}\ndesign -stash {side}\n")


def _vhdl_netlist(side: str, trees: Trees, proj: Any, top: str, params: dict[str, str], work: Path,
                  timeout_s: int, cancel: threading.Event | None = None) -> tuple[Path | None, str]:
    ghdl = proj.compiler.get("ghdl") or {}
    args = [f"--std={ghdl.get('std', '08')}", *[str(o) for o in ghdl.get("ghdl_options") or []]]
    if "-fsynopsys" in args:
        stub = Path(__file__).resolve().parents[1] / "frontends" / "ghdl" / "stubs" / "synopsys_attributes.vhd"
        if stub.is_file():
            args += ["--work=synopsys", stub.as_posix()]
    groups: dict[str, list[str]] = {}
    for s in proj.sources:
        if s.language.value == "vhdl" and trees.has(side, s.path):
            groups.setdefault(s.library or "work", []).append(trees.map(side, s.path))
    for lib in sorted(groups, key=lambda x: x == "work"):   # the other libraries first
        args += [f"--work={lib}", *groups[lib]]
    args += [f"-g{k}={v}" for k, v in params.items()]
    args += ["-e", top]
    out = work / f"{side}_netlist.v"
    env = dict(os.environ)
    env["PYTHONPATH"] = str(Path(socrtl.__file__).resolve().parent.parent) + os.pathsep + env.get("PYTHONPATH", "")
    rc, stdout, stderr, timed_out, cancelled = _run_cancellable(
        [sys.executable, "-m", "socrtl.workers.ghdl_synth", str(out), *args], None, timeout_s, env=env, cancel=cancel)
    if cancelled:
        return None, "cancelled"
    if timed_out:
        return None, f"GHDL synthesis timed out after {timeout_s}s"
    if rc or not out.is_file():
        said = [ln.strip() for ln in f"{stderr}\n{stdout}".splitlines() if ln.strip()][-4:]
        return None, "GHDL could not synthesize it: " + (" | ".join(said) or f"exit {rc}")
    return out, ""


def _vhdl_side(side: str, net: Path, top: str) -> tuple[str, list[str]]:
    text = net.read_text("utf-8", "replace")
    modules = re.findall(r"^module\s+(\S+)", text, re.M)
    others = [m for m in modules if m != top]
    auto = sorted(set(re.findall(r"^\s*(?:\(\*.*?\*\)\s*)?(?:wire|reg)\s*(?:\[[^\]]*\]\s*)?(n\d+)\s*;", text, re.M)))
    hide = f"rename -hide {' '.join(f'{top}/w:{n}' for n in auto)}\n" if auto else ""
    script = (f"log @@read {side}\ndesign -reset\nread_verilog {net.name}\nhierarchy -top {top}\n"
              + "".join(f"blackbox {m}\n" for m in others) + f"proc\nopt_clean\n{hide}rename {top} {side}\n"
              + f"design -stash {side}\n")
    return script, others


_STATUS = re.compile(r"Of those cells (\d+) are proven and (\d+) are unproven")
_UNPROVEN = re.compile(r"Unproven \$equiv \S+: \\?(\S+?)_gold(?: \[(\d+)\])?")
_NO_MODEL = re.compile(r"No SAT model available for cell \\?(\S+?)(?:_gate|_gold)? \((\S+)\)")


def _verdict(rc: int, log: str) -> tuple[str, str, list[str], int, int]:
    """(verdict, reason, differences, proven, unproven) from the Yosys log of one check."""
    phase = "?"
    for line in log.splitlines():
        if "@@" in line:                        # the markers the script logs before each part
            phase = line.split("@@", 1)[1].strip()
        if line.startswith("ERROR:"):
            break
    err = next((ln for ln in log.splitlines() if ln.startswith("ERROR:")), None)
    stats = _STATUS.findall(log)
    bits: dict[str, set[str]] = {}
    last = log.rsplit("Executing EQUIV_STATUS", 1)[-1]          # the final status (after induction)
    for name, bit in _UNPROVEN.findall(last if _UNPROVEN.search(last) else log):
        bits.setdefault(name, set()).add(bit)
    diffs = [f"{n}" + (f" ({len(b)} bit{'s' if len(b) > 1 else ''})" if any(b) else "") for n, b in sorted(bits.items())]
    if err:
        m = _NO_MODEL.search(err)
        if m and stats:
            return (NOT_PROVEN, f"the inputs of black box {m.group(1)} ({m.group(2)}) could not be proven equal",
                    [f"inputs of {m.group(1)}"] + diffs, int(stats[-1][0]), int(stats[-1][1]))
        where = "reading the design before" if "read gold" in phase else "reading the design now" \
            if "read gate" in phase else "comparing"
        return NOT_CHECKED, f"{where}: {err[6:].strip()}", [], 0, 0
    if not stats:
        return NOT_CHECKED, "Yosys gave no result" + (f" (exit {rc})" if rc else ""), [], 0, 0
    proven, unproven = int(stats[-1][0]), int(stats[-1][1])
    if proven + unproven == 0:
        return NOT_CHECKED, "nothing in common to compare (no signal with the same name on both sides)", [], 0, 0
    if unproven == 0:
        return EQUIVALENT, "", [], proven, 0
    return NOT_PROVEN, f"{unproven} of {proven + unproven} compared bits not proven equal", diffs, proven, unproven


# ------------------------------------------------------------------------------------------------- the check
def check(project: Any, db: Path, changes_root: Path | None, scope: str | None = None, since: str | None = None,
          out_root: Path | None = None, depth: int = 8, timeout_s: int = 900, jobs: int = 2,
          say: Callable[[str], None] = lambda _m: None, cancel: threading.Event | None = None) -> dict[str, Any]:
    """Check every changed module in ``scope``. Returns the equiv.yaml content (``folder`` = where it was written).
    ``since``: the snapshot to compare with - default the previous build (what the last change did); ``"baseline"`` the
    first build; or a snapshot id. ``cancel``: optional Event to cancel a running check cleanly."""
    why = available()
    if why:
        raise EquivError(why)
    if cancel is not None and cancel.is_set():
        raise EquivError("cancelled")
    from socrtl.model.persistence import SnapshotStore
    from socrtl.services import review_service as RV
    from socrtl.services.compilation_service import CompilationManager

    root = Path(project.root_dir)
    t0 = time.monotonic()
    with SnapshotStore(db) as store:
        base = RV._pick_snapshot(store, since or "previous")
        since = base["snapshot_id"]          # the diffs below: from that same snapshot
        latest = store.latest_snapshot_id()
        chk = CompilationManager(store).check_inputs(project, latest)
        if not chk.up_to_date:
            raise EquivError(f"the design changed since its last build ({chk.reason}): Build & Check first, so that the "
                             "check compares what is on disk")
        say("loading the baseline and the latest build ...")
        gold_m, gate_m = store.load(base["snapshot_id"]), store.load(latest)
    review = RV.collect(root, db, changes_root, since, structure=False)
    changed = {fc.rel: fc for fc in review.files}
    gx, gd = _M(gate_m), _M(gold_m)
    top_inst = next((i for i in gate_m.instances if i.is_top), None)
    scope = scope or (top_inst.path if top_inst else None)
    if scope is None or scope not in gx.inst:
        raise EquivError(f"no instance {scope!r} in the design" if scope else "the design has no top instance")
    in_scope = [i for i in gate_m.instances if i.path == scope or i.path.startswith(scope + ".")]
    notes: list[str] = []

    # which modules changed (their own text; VHDL: the entity's or an architecture's file)
    def files_of(mx: _M, kinds: set[str]) -> set[str]:
        return {f.rel_path for d in mx.m.definitions if d.kind.value in kinds for f in [mx.file_of(d)] if f is not None}

    module_files = files_of(gx, MODULE_KINDS | {"VHDL_ARCHITECTURE"}) | files_of(gd, MODULE_KINDS | {"VHDL_ARCHITECTURE"})
    shared_files = files_of(gx, {"SV_PACKAGE", "SV_INTERFACE"}) | files_of(gd, {"SV_PACKAGE", "SV_INTERFACE"})
    shared_change = [rel for rel in changed if rel not in module_files]          # an include file, or not compiled
    pkg_change = [rel for rel in changed if rel in shared_files]                 # a package / interface
    non_mod_changed = sorted(set(shared_change + pkg_change))

    from functools import lru_cache

    @lru_cache(maxsize=None)
    def gold_bytes(rel: str) -> bytes | None:
        fc = changed.get(rel)
        if fc is None:
            f = next((f for f in gold_m.files if f.rel_path == rel), None)
            try:
                return Path(f.path).read_bytes() if f else None
            except OSError:
                return None
        return fc.before if fc.before_known else None

    @lru_cache(maxsize=None)
    def gate_bytes(rel: str) -> bytes | None:
        fc = changed.get(rel)
        if fc is not None:
            return fc.after
        f = next((f for f in gate_m.files if f.rel_path == rel), None)
        try:
            return Path(f.path).read_bytes() if f else None
        except OSError:
            return None

    # Narrow package / interface / header changes conservatively to files that actually reference them
    # (transitively across packages/headers); fall back to checking everything if any changed non-module file
    # has no identifiable symbol/header name or might affect compilation globally (e.g. manifest/filelist/macros).
    everything = False
    affected_by_shared: set[str] = set()
    if non_mod_changed:
        all_rels = sorted({f.rel_path for f in (*gate_m.files, *gold_m.files)})
        def_names_by_file: dict[str, set[str]] = {}
        for mx in (gx, gd):
            for d_ in mx.m.definitions:
                if d_.kind.value in ("SV_PACKAGE", "SV_INTERFACE"):
                    fd = mx.file_of(d_)
                    if fd is not None:
                        def_names_by_file.setdefault(fd.rel_path, set()).add(d_.name)
        seed_tokens: set[str] = set()
        can_narrow = True
        for rel in non_mod_changed:
            if rel in def_names_by_file:
                seed_tokens.update(def_names_by_file[rel])
            elif Path(rel).suffix.lower() in (".svh", ".vh", ".h"):
                seed_tokens.add(Path(rel).name)
            else:
                can_narrow = False
                break
        if can_narrow and seed_tokens:
            def _file_text(rel: str) -> str:
                b1, b2 = gate_bytes(rel), gold_bytes(rel)
                return ((b1.decode("utf-8", "replace") if b1 else "") + "\n"
                        + (b2.decode("utf-8", "replace") if b2 else ""))

            texts = {rel: _file_text(rel) for rel in all_rels}
            # Transitive closure: if a changed header/pkg is referenced by another pkg/header, propagate its tokens too
            frontier = set(seed_tokens)
            seen_tokens = set(seed_tokens)
            affected_by_shared.update(non_mod_changed)
            while frontier:
                pat = re.compile("|".join(
                    (re.escape(t) if "." in t else rf"\b{re.escape(t)}\b") for t in sorted(frontier)))
                next_tokens: set[str] = set()
                for rel, txt in texts.items():
                    if rel in affected_by_shared:
                        continue
                    if pat.search(txt):
                        affected_by_shared.add(rel)
                        for dn in def_names_by_file.get(rel, ()):
                            if dn not in seen_tokens:
                                next_tokens.add(dn)
                        if Path(rel).suffix.lower() in (".svh", ".vh", ".h") and Path(rel).name not in seen_tokens:
                            next_tokens.add(Path(rel).name)
                seen_tokens.update(next_tokens)
                frontier = next_tokens
            notes.append("shared file(s) changed (" + ", ".join(non_mod_changed[:5])
                         + "): checking modules whose sources reference them")
        else:
            everything = True
            notes.append("a file that is not a module of its own changed (" + ", ".join(non_mod_changed[:5])
                         + "): it may be included or imported anywhere, so every module in the scope is checked")

    modules: dict[str, list[Any]] = {}
    for i in in_scope:
        d = gx.defs.get(i.definition_id)
        if d is not None and d.kind.value in MODULE_KINDS:
            modules.setdefault(d.name, []).append(i)
    results: list[ModuleCheck] = []
    todo: list[tuple[str, Any, list[Any]]] = []
    unchanged = 0
    for name, insts in sorted(modules.items()):
        d = gx.by_name[name]
        old = gd.by_name.get(name)
        lang = "VHDL" if d.kind.value == "VHDL_ENTITY" else "SystemVerilog"
        if old is None:
            results.append(ModuleCheck(name, lang, NOT_CHECKED, "added after the baseline (nothing to compare with)",
                                       instances=[i.path for i in insts]))
            continue
        f = gx.file_of(d)
        if d.kind.value == "VHDL_ENTITY":
            files = _arch_files(gx, name) | _arch_files(gd, name)
            is_changed = any(r in changed or r in affected_by_shared for r in files)
        else:
            rel = f.rel_path if f else None
            fo = gd.file_of(old)
            if rel is None or fo is None:
                is_changed = ((rel in changed or rel in affected_by_shared) if rel else False)
            else:
                is_changed = (gx.text(d, gate_bytes(rel)) != gd.text(old, gold_bytes(fo.rel_path))
                              or rel in affected_by_shared or fo.rel_path in affected_by_shared)
        if not (is_changed or everything):
            unchanged += 1
            continue
        rel = f.rel_path if f else None
        if rel in changed and not changed[rel].before_known:
            results.append(ModuleCheck(name, lang, NOT_CHECKED, f"no earlier copy of {rel} (git history, or "
                                       "review: keep_sources: true in project.yaml)", instances=[i.path for i in insts]))
            continue
        todo.append((name, d, insts))
    for name in sorted(set(gd.by_name) - set(gx.by_name)):
        if any(i.path == scope or i.path.startswith(scope + ".") for i in gold_m.instances
               if gd.defs.get(i.definition_id) is not None and gd.defs[i.definition_id].name == name):
            results.append(ModuleCheck(name, "-", NOT_CHECKED, "removed since the baseline"))
    say(f"{len(todo)} changed module(s) to check, {unchanged} unchanged in {scope}"
        + (f", {len(results)} not checkable" if results else ""))

    trees = None
    if todo:
        paths = sorted({f.path for f in gold_m.files} | {f.path for f in gate_m.files}
                       | {str(s.path) for s in project.sources} | {str(p) for p in project.include_dirs}
                       | {str(p) for p in project.library_dirs} | {str(p) for p in project.library_files})
        say(f"copying the two designs into a local folder ({len(paths)} paths) ...")
        rel_of = {os.path.normpath(f.path): f.rel_path for f in (*gold_m.files, *gate_m.files)}

        def g(side_fn: Callable[[str], bytes | None]) -> Callable[[str], bytes | None]:
            def get(p: str) -> bytes | None:
                rel = rel_of.get(os.path.normpath(p))
                if rel is not None:
                    return side_fn(rel)
                return None if os.path.isdir(p) else _read(p)
            return get

        dir_paths = [p for p in paths if os.path.isdir(p)]
        trees = Trees(root, [p for p in paths if p not in dir_paths], g(gold_bytes), g(gate_bytes))
        for d_ in dir_paths:
            for side in ("gold", "gate"):
                Path(trees.map(side, d_)).mkdir(parents=True, exist_ok=True)

    out_root = Path(out_root or root / "reports" / "equiv")
    now = datetime.now()
    what = "design" if top_inst is not None and scope == top_inst.path else RV.slug(scope.split(".")[-1])
    name0 = f"equiv_{what}_{now.strftime('%Y-%m-%d_%H%M')}"
    folder, n = out_root / name0, 2
    while folder.exists():
        folder, n = out_root / f"{name0}_{n}", n + 1
    (folder / "logs").mkdir(parents=True)

    def one(job: tuple[str, Any, list[Any], dict[str, str], int]) -> ModuleCheck:
        name, d, insts, params, k = job
        lang = "VHDL" if d.kind.value == "VHDL_ENTITY" else "SystemVerilog"
        mc = ModuleCheck(name, lang, NOT_CHECKED, params=params,
                         instances=[i.path for i in insts if dict(i.parameter_values) == params])
        if cancel is not None and cancel.is_set():
            mc.reason = "cancelled"
            return mc
        t = time.monotonic()
        rep = mc.instances[0] if mc.instances else insts[0].path
        # the interface first: different ports = an intended change, nothing to prove
        old_rep = rep if rep in gd.inst else next((i.path for i in gold_m.instances if gd.defs.get(i.definition_id)
                                                   and gd.defs[i.definition_id].name == name), None)
        sig_now = gx.port_sig(rep, d)
        sig_old = gd.port_sig(old_rep, gd.by_name[name]) if old_rep else {}
        if sig_now != sig_old:
            mc.verdict = INTERFACE_CHANGED
            mc.differences = ([f"+ {p} ({v[0]}, {v[1]} bit)" for p, v in sig_now.items() if p not in sig_old]
                              + [f"- {p}" for p in sig_old if p not in sig_now]
                              + [f"~ {p}: {sig_old[p][0]} {sig_old[p][1]} -> {v[0]} {v[1]}" for p, v in sig_now.items()
                                 if p in sig_old and sig_old[p] != v])
            mc.reason = "the module's ports changed (an intended interface change, e.g. connect / add port)"
            mc.seconds = time.monotonic() - t
            return mc
        work = Path(tempfile.mkdtemp(prefix=f"m{k}-", dir=trees.tmp))
        kids_now = [c for i in insts if dict(i.parameter_values) == params for c in gx.children.get(i.id, [])]
        kids_old = [c for p in mc.instances if p in gd.inst for c in gd.children.get(gd.inst[p].id, [])]
        bb = sorted({gx.defs[c.definition_id].name for c in kids_now if c.definition_id in gx.defs}
                    | {gd.defs[c.definition_id].name for c in kids_old if c.definition_id in gd.defs})
        mc.black_boxes = bb
        # sub-instances whose ports differ before / now: what passes through them cannot be paired
        moved_ports = sorted({f"{c.name} ({gx.defs[c.definition_id].name})" for c in kids_now
                              if c.definition_id in gx.defs and c.path in gd.inst
                              and gd.defs.get(gd.inst[c.path].definition_id) is not None
                              and gx.port_sig(c.path, gx.defs[c.definition_id])
                              != gd.port_sig(c.path, gd.defs[gd.inst[c.path].definition_id])})
        try:
            if lang == "SystemVerilog":
                stubs = []
                for b in bb:
                    src, dx = (gx, gx.by_name.get(b)) if b in gx.by_name else (gd, gd.by_name.get(b))
                    if dx is None:
                        mc.reason = f"black box {b}: no definition known"
                        return mc
                    paths_b = [c.path for c in (kids_now if src is gx else kids_old)
                               if src.defs.get(c.definition_id) is dx]
                    text, why = stub_for(b, src, paths_b, dx)
                    if text is None:
                        mc.reason = why
                        return mc
                    stubs.append(text)
                (work / "stubs.v").write_text("".join(stubs), encoding="utf-8")
                script = (_sv_side("gold", trees, project, name, params, bb, work)
                          + _sv_side("gate", trees, project, name, params, bb, work))
                prelude = "read_verilog -lib stubs.v\n" if bb else ""
            else:
                nets = {}
                for side in ("gold", "gate"):
                    net, why = _vhdl_netlist(side, trees, project, name, params, work, timeout_s, cancel=cancel)
                    if net is None:
                        mc.reason = "cancelled" if why == "cancelled" else f"{'before' if side == 'gold' else 'now'}: {why}"
                        return mc
                    nets[side] = net
                s_gold, others = _vhdl_side("gold", nets["gold"], name)
                s_gate, _o = _vhdl_side("gate", nets["gate"], name)
                script = s_gold + s_gate
                prelude = "".join(f"design -copy-from gold -as {m} {m}\n" for m in others)
            script += ("log @@compare\ndesign -reset\n" + prelude
                       + "design -copy-from gold -as gold gold\ndesign -copy-from gate -as gate gate\n"
                       + "equiv_make gold gate equiv\nhierarchy -top equiv -check\nasync2sync\n"
                       + f"equiv_simple -seq {depth}\nequiv_status\nequiv_induct -seq {depth}\nequiv_status\n")
            rc, log = run_yosys(script, work, "check", timeout_s, cancel=cancel)
            mc.verdict, mc.reason, mc.differences, mc.proven, mc.unproven = _verdict(rc, log)
            if mc.verdict == NOT_PROVEN and moved_ports:
                mc.reason = (f"sub-instance {', '.join(moved_ports)} has other ports now (see its own result): what is "
                             f"connected through it cannot be proven equal ({mc.reason})")
            tag = f"{name}" + (f"_{k}" if k else "")
            (folder / "logs" / f"{tag}.ys").write_text(script, encoding="utf-8")
            (folder / "logs" / f"{tag}.log").write_text(log, encoding="utf-8")
            if (work / "stubs.v").is_file():
                shutil.copy(work / "stubs.v", folder / "logs" / f"{tag}_stubs.v")
            mc.log = (folder / "logs" / f"{tag}.log").as_posix()
        finally:
            mc.seconds = round(time.monotonic() - t, 2)
        return mc

    jobs_list = []
    for name, d, insts in todo:
        specs: list[dict[str, str]] = []
        for i in insts:
            p = dict(i.parameter_values)
            if p not in specs:
                specs.append(p)
        if len(specs) > MAX_SPECIALIZATIONS:
            notes.append(f"{name}: {len(specs)} parameter sets in the scope, the first {MAX_SPECIALIZATIONS} are checked")
        for k, p in enumerate(specs[:MAX_SPECIALIZATIONS]):
            jobs_list.append((name, d, insts, p, k))
    try:
        with ThreadPoolExecutor(max(1, jobs)) as ex:
            for mc in ex.map(one, jobs_list):
                say(f"  {mc.verdict:<17} {mc.module}" + (f" {mc.params}" if mc.params else "")
                    + (f" - {mc.reason}" if mc.reason else "") + f"  ({mc.seconds:.1f}s)")
                results.append(mc)
    finally:
        if trees:
            trees.close()
    order = {EQUIVALENT: 3, NOT_PROVEN: 0, INTERFACE_CHANGED: 1, NOT_CHECKED: 2}
    results.sort(key=lambda r: (order.get(r.verdict, 9), r.module))
    data = {
        "kind": "equivalence", "tool": f"SoC Builder {socrtl.__version__}", "created": now.isoformat(timespec="seconds"),
        "project": root.as_posix(), "scope": scope, "folder": folder.as_posix(),
        "compared": {"from": {"snapshot": base["snapshot_id"], "built": base["created_at"], "what": base.get("why")},
                     "to": f"the files now (last build: snapshot {latest})"},
        "summary": {v: sum(1 for r in results if r.verdict == v) for v in (EQUIVALENT, NOT_PROVEN, INTERFACE_CHANGED,
                                                                           NOT_CHECKED)} | {"unchanged": unchanged},
        "seconds": round(time.monotonic() - t0, 1),
        "modules": [asdict(r) for r in results], "notes": notes,
        "how": "each changed module compared on its own (before = gold, now = gate) by Yosys equiv_make / equiv_simple / "
               f"equiv_induct (depth {depth}); all its sub-instances are black boxes (ports only)",
    }
    import yaml

    (folder / "equiv.yaml").write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=120), "utf-8")
    (folder / "README.txt").write_text(_readme(data), encoding="utf-8")
    return data


def _read(p: str) -> bytes | None:
    try:
        return Path(p).read_bytes()
    except OSError:
        return None


def _readme(d: dict[str, Any]) -> str:
    s = d["summary"]
    lines = [f"Equivalence check of {d['scope']}", "=" * (24 + len(d["scope"])), "",
             f"Made by {d['tool']} on {d['created'].replace('T', ' ')[:16]}; project {d['project']}",
             f"Compared: snapshot {d['compared']['from']['snapshot']} ({d['compared']['from']['what']}) -> "
             f"{d['compared']['to']}", f"How: {d['how']}.", "",
             f"{s[EQUIVALENT]} equivalent, {s[NOT_PROVEN]} not proven, {s[INTERFACE_CHANGED]} interface changed, "
             f"{s[NOT_CHECKED]} not checked; {s['unchanged']} module(s) unchanged (not compared).", "",
             "EQUIVALENT         proven equal for all inputs (outputs, registers, black-box inputs with the same names)",
             "NOT PROVEN         some signals could not be proven equal: a real difference, or a change the check",
             "                   cannot see through (renamed / re-encoded registers): look at the listed signals",
             "INTERFACE CHANGED  the module's ports changed (intended for connect / add port)",
             "NOT CHECKED        see the reason", "", "Modules:"]
    for m in d["modules"]:
        lines.append(f"  {m['verdict']:<18} {m['module']} ({m['language']})" + (f" {m['params']}" if m["params"] else ""))
        if m["reason"]:
            lines.append(f"      {m['reason']}")
        lines += [f"      {x}" for x in m["differences"][:20]]
        if m["black_boxes"]:
            lines.append(f"      black boxes: {', '.join(m['black_boxes'])}")
    if d["notes"]:
        lines += ["", "Notes:"] + [f"  {n}" for n in d["notes"]]
    lines += ["", "logs/ has each module's Yosys script (.ys), log and black-box stubs: rerun one with",
              "  yowasp-yosys -s logs/<module>.ys   (from a folder with the design files laid out as in the script)"]
    return "\n".join(lines) + "\n"
