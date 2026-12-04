"""Editor semantic navigation: go to definition, find references, rename support for a text position.

Everything comes from the compiled model (declaration / reference / instantiation regions recorded by the compiler
frontend); there is no text scanning. A position that is not inside a region the compiler recorded is reported as "no
symbol here" instead of being guessed from the characters under the cursor.

Symbols: module (declaration = its name, references = every instantiation of it), instance name, signal / port of a module
(declaration, every reference in that module, every ``.port(`` connection to it from a parent). Names are resolved per
*definition*, so the copies of a generate/array statement are one symbol.
"""

from __future__ import annotations

from typing import Any

from socrtl.model.schema import DesignModel, SourceOrigin

_CACHE: dict[str, "_Index"] = {}


class _Index:
    def __init__(self, m: DesignModel) -> None:
        self.m = m
        files = {f.id: f.rel_path for f in m.files}
        regs = {r.id: r for r in m.regions}
        self.def_by_id = {d.id: d for d in m.definitions}
        self.inst_by_id = {i.id: i for i in m.instances}
        ports = {}
        for p in m.ports:
            ports.setdefault(p.definition_id, set()).add(p.name)
        self.ports = ports
        # occurrence: (rel, line, col, end_line, end_col, key, role)
        occ: list[tuple[str, int, int, int, int, tuple, str]] = []
        seen: set[tuple] = set()

        def add(rid: str | None, key: tuple, role: str, length: int | None = None) -> None:
            r = regs.get(rid) if rid else None
            if r is None or r.origin != SourceOrigin.DIRECT_SOURCE:
                return
            end_line, end_col = r.end_line, r.end_col
            if length is not None:
                end_line, end_col = r.start_line, r.start_col + length
            elif r.end_line != r.start_line:
                return
            row = (files[r.file_id], r.start_line, r.start_col, end_line, end_col, key, role)
            if row[:5] + (role,) in seen:
                return
            seen.add(row[:5] + (role,))
            occ.append(row)

        for ds in m.definition_syntax:
            d = self.def_by_id[ds.definition_id]
            add(ds.name_region_id, ("def", d.id), "declaration", len(d.name))
            for dec in ds.declarations:
                for x in dec.declarators:
                    add(x.region_id, ("var", d.id, x.name), "declaration", len(x.name))
            for pi in ds.port_items:
                add(pi.declarator_region_id, ("var", d.id, pi.name), "declaration", len(pi.name))
        for sx in m.instance_syntax:
            inst = self.inst_by_id.get(sx.instance_id)
            if inst is None:
                continue
            add(sx.module_name_region_id, ("def", inst.definition_id), "instantiation", len(inst.definition_name))
            parent = self.inst_by_id.get(inst.parent_id or "")
            if parent is not None:
                add(sx.name_region_id, ("inst", parent.definition_id, inst.name), "declaration", len(inst.name))
            for it in sx.items:
                if it.name and it.kind in ("named", "implicit_named"):
                    add(it.item_region_id, ("var", inst.definition_id, it.name), "connection", len(it.name) + 1)
        for r in m.references:
            if r.target_definition_id and r.target_name:
                add(r.region_id, ("var", r.target_definition_id, r.target_name), "reference",
                    len(r.target_name))
        self.occ = occ

    def at(self, rel: str, line: int, col: int):
        best = None
        for o in self.occ:
            if o[0] == rel and (o[1], o[2]) <= (line, col) < (o[3], o[4]):
                if best is None or (o[3] - o[1], o[4] - o[2]) < (best[3] - best[1], best[4] - best[2]):
                    best = o
        return best


def _loc(o) -> dict[str, Any]:
    return {"rel_path": o[0], "line": o[1], "col": o[2], "end_line": o[3], "end_col": o[4], "role": o[6]}


def symbol_at(m: DesignModel, rel_path: str, line: int, col: int) -> dict[str, Any] | None:
    ix = _CACHE.get(m.snapshot_id)
    if ix is None:
        _CACHE.clear()
        ix = _CACHE[m.snapshot_id] = _Index(m)
    hit = ix.at(rel_path, line, col)
    if hit is None:
        return None
    key = hit[5]
    same = [o for o in ix.occ if o[5] == key]
    decl = next((o for o in same if o[6] == "declaration"), None)
    refs = sorted((o for o in same if o[6] != "declaration"), key=lambda o: (o[0], o[1], o[2]))
    kind, name, owner, rename = "", "", "", {"supported": False, "reason": ""}
    if key[0] == "def":
        d = ix.def_by_id[key[1]]
        kind, name, owner = "module", d.name, d.name
        rename["reason"] = "renaming a module changes every instantiation and the file layout: not supported"
    elif key[0] == "inst":
        d = ix.def_by_id[key[1]]
        kind, name, owner = "instance", key[2], d.name
        rename["reason"] = "renaming an instance changes every hierarchical path (and exported files): not supported"
    else:
        d = ix.def_by_id[key[1]]
        name, owner = key[2], d.name
        is_port = name in ix.ports.get(d.id, ())
        kind = "port" if is_port else "signal"
        if is_port:
            rename["reason"] = "renaming a port changes the module interface and every instantiation: not supported"
        else:
            rename = {"supported": True, "reason": "", "module": d.name, "name": name}
    # the elaborated objects this text stands for (one per instance of the module): what the GUI traces / shows
    insts = sorted(i.path for i in m.instances if i.definition_id == key[1])
    objects = insts if key[0] == "def" else [f"{p}.{name}" for p in insts]
    return {"symbol": {"kind": kind, "name": name, "module": owner},
            "objects": objects[:200], "objects_total": len(objects),
            "at": _loc(hit), "declaration": _loc(decl) if decl else None,
            "references": [_loc(o) for o in refs], "rename": rename}
