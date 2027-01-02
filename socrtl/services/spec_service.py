"""Spec Studio, step 1: the section template and the creation of ``spec/<ip>/``. See docs/SPEC_STUDIO_REQUIREMENTS.md."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

from socrtl.services.spec_regmap import problems as register_problems
from socrtl.services.query_service.schematic import model_index
from socrtl.services.spec_ip import ip_spec_notes
from socrtl.model.schema import DesignModel
from socrtl.services.spec_draft import draft_data, draft_problems, dump

TEMPLATE_FILE = "spec_template.yaml"
TYPES = ("text", "generated", "table")

DEFAULT_TEMPLATE = """\
version: 1
levels:
  ip:
    - {id: overview,  type: text,      title: Overview, required: true, guide: "Purpose, place in the SoC, main use cases."}
    - {id: features,  type: table,     title: Features and requirements, columns: [ID, Feature, Requirement ref, Block]}
    - {id: diagram,   type: generated, source: schematic, title: Architecture}
    - {id: ifs,       type: generated, source: interfaces, title: Interfaces and I/O}
    - {id: params,    type: generated, source: parameters, title: Parameters}
    - id: design
      type: text
      title: Design description
      required: true
      guide: "Functions, modes, reset and programming sequence, normal and error flow. Figures: ```fsm (FROM -> TO : condition) and ```timing (name : clock 6, or name : 0 1 1 . x)."
      per_block: [Behaviour, State machine, Timing, Corner cases and errors]
    - {id: registers, type: table,     title: Registers, columns: [Offset, Name, Bits, Access, Reset, Description]}
    - {id: errors,    type: table,     title: Interrupts and errors, columns: [Source, Condition, Hardware action, Software recovery]}
    - {id: perf,      type: text,      title: Performance and timing, guide: "Throughput, latency, clock target, critical paths, clock domain crossings."}
    - {id: powerdft,  type: text,      title: Low power and DFT, guide: "Clock gating, power domains, scan and test considerations."}
    - {id: verif,     type: table,     title: Verification points, columns: [ID, Feature ID, Scenario, Expected result]}
    - {id: limits,    type: text,      title: Limitations and open issues}
"""


class SpecError(Exception):
    pass


def load_template(root: Path, level: str = "ip") -> tuple[int, list[dict[str, Any]]]:
    """(version, sections) of ``spec/spec_template.yaml``, or of the built-in default when there is none."""
    path = root / "spec" / TEMPLATE_FILE
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8") if path.is_file() else DEFAULT_TEMPLATE)
    except (OSError, yaml.YAMLError) as exc:
        raise SpecError(f"{path}: {exc}") from exc
    sections = ((data or {}).get("levels") or {}).get(level) if isinstance(data, dict) else None
    if not isinstance(sections, list) or not sections:
        raise SpecError(f"{path}: no sections for level '{level}'")
    seen: set[str] = set()
    for s in sections:
        sid = str(s.get("id", "")) if isinstance(s, dict) else ""
        if not re.fullmatch(r"[A-Za-z0-9_-]+", sid) or sid in seen:
            raise SpecError(f"{path}: every section needs a unique id (letters, digits, _ -): {s}")
        if s.get("type") not in TYPES:
            raise SpecError(f"{path}: section '{sid}': type must be one of {', '.join(TYPES)}")
        seen.add(sid)
    return int(data.get("version", 1)), sections


def spec_sections(root: Path, data: dict[str, Any]) -> list[dict[str, Any]]:
    """The sections of one spec: its own list in spec.yaml when the designer changed it, else the template's."""
    own = data.get("sections")
    if not own:
        return load_template(root)[1]
    seen: set[str] = set()
    for s in own:
        sid = str(s.get("id", "")) if isinstance(s, dict) else ""
        if not re.fullmatch(r"[A-Za-z0-9_-]+", sid) or sid in seen or s.get("type") not in TYPES:
            raise SpecError(f"spec.yaml: a section needs a unique id and a type ({', '.join(TYPES)}): {s}")
        seen.add(sid)
    return own


def sections_of(root: Path, ip: str) -> list[dict[str, Any]]:
    return spec_sections(root, _load(root, ip)[1])


def _write_sections(folder: Path, sections: list[dict[str, Any]]) -> None:
    """Replace only the ``sections:`` list of spec.yaml, so the rest of the file (and its comments) stays as written."""
    path = folder / "spec.yaml"
    text = path.read_text(encoding="utf-8-sig").rstrip("\n") + "\n"
    text = re.sub(r"(?m)^sections:.*\n(?:(?:(?:#.*)?\n)*[ \t-].*\n)*", "", text)
    path.write_text(text + yaml.safe_dump({"sections": sections}, sort_keys=False, allow_unicode=True), encoding="utf-8")


def add_section(root: Path, ip: str, sid: str, title: str = "") -> None:
    """Add a section to one spec. A removed template section comes back as it was; its text file was kept."""
    folder, data = _load(root, ip)
    sections = list(spec_sections(root, data))
    if not re.fullmatch(r"[A-Za-z0-9_-]+", sid) or any(s["id"] == sid for s in sections):
        raise SpecError(f"section '{sid}': the id is not valid or already used")
    known = next((s for s in load_template(root)[1] if s["id"] == sid), None)
    sections.append(known or {"id": sid, "type": "text", "title": title or sid})
    _write_sections(folder, sections)
    file = folder / "sections" / f"{sid}.md"
    if not file.exists() and sections[-1]["type"] != "generated":
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(f"# {sections[-1].get('title') or sid}\n\n", encoding="utf-8")


def remove_section(root: Path, ip: str, sid: str) -> None:
    """Take a section out of one spec. Its text file is never deleted."""
    folder, data = _load(root, ip)
    sections = list(spec_sections(root, data))
    left = [s for s in sections if s["id"] != sid]
    if len(left) == len(sections) or not left:
        raise SpecError(f"cannot remove section '{sid}'")
    _write_sections(folder, left)


def _value(x: Any) -> str:
    return str(getattr(x, "value", x) or "")


def _facts(model: DesignModel, path: str) -> tuple[str, list[dict[str, Any]], list[dict[str, Any]]]:
    """(module name, direct sub-blocks, ports) of the instance at ``path``."""
    ix = model_index(model)   # cached per snapshot: no scan of the whole design per block
    inst = ix.inst.get(path)
    if inst is None:
        raise SpecError(f"no instance '{path}' in the snapshot")
    below = sorted(ix.children.get(inst.id, ()), key=lambda i: i.path)   # generate scopes are not instances
    blocks = [{"name": i.path[len(path) + 1:], "module": i.definition_name, "state": "real", "rtl": i.path,
               "review": "ok"} for i in below]
    pdef = ix.port_by_id
    ends = [e for e in ix.eps_of.get(inst.id, ()) if _value(e.kind).lower() == "port"]
    ends.sort(key=lambda e: (getattr(pdef.get(e.port_id or ""), "index", 1 << 30), e.name))
    ports = [{"name": e.name, "state": "real", "direction": _value(e.direction).lower(), "width": str(e.width or 1),
              "description": ""} for e in ends]
    return inst.definition_name, blocks, ports


def spec_signals(model: DesignModel | None, root: Path, ip: str) -> list[dict[str, str]]:
    """The signals a figure can name: the ports of the block, then the pins of its sub-blocks."""
    _folder, data = _load(root, ip)
    out = [{"name": str(p.get("name")), "label": f"port, {p.get('direction')} {p.get('width')} bit"} for p in data.get("ports") or []]
    for b in data.get("blocks") or []:
        pins = b.get("pins")
        if not pins and model is not None and b.get("rtl"):
            try:
                pins = _facts(model, str(b["rtl"]))[2]
            except SpecError:   # gone from the design
                pins = []
        out += [{"name": f"{b.get('name')}.{p.get('name')}", "label": f"{p.get('direction')} {p.get('width')} bit"} for p in pins or []]
    return out


def add_block_notes(root: Path, ip: str, blocks: list[dict[str, Any]]) -> None:
    """A "## name (module)" part in the design description for every block that has none. Nothing is removed."""
    folder, data = _load(root, ip)
    section = next((s for s in spec_sections(root, data) if s["id"] == "design"), None)
    if not section or not section.get("per_block"):
        return
    path = folder / "sections" / "design.md"
    text = path.read_text(encoding="utf-8-sig") if path.is_file() else f"# {section.get('title') or 'design'}\n\n"
    added = ""
    for b in blocks:
        name, module = str(b.get("name")), str(b.get("module") or b.get("name"))
        if not re.search(rf"(?m)^## {re.escape(name)} \(", text):
            body = ip_spec_notes(b) or "".join(f"### {h}\n\nTODO\n\n" for h in section["per_block"])   # an IP brings its own
            added += f"## {name} ({module})\n\n{body}\n"
    if added:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text.rstrip() + "\n\n" + added, encoding="utf-8")


def rtl_pins(model: DesignModel, module: str) -> list[dict[str, str]]:
    """name / direction / width of the ports of ``module``, taken from its first instance."""
    path = min((i.path for i in model.instances if i.definition_name == module), default=None)
    if path is None:
        raise SpecError(f"no instance of module '{module}' in the design")
    return [{k: p[k] for k in ("name", "direction", "width")} for p in _facts(model, path)[2]]


def rtl_params(model: DesignModel, module: str) -> list[dict[str, str]]:
    """name / type / value of the parameters of ``module`` (localparams left out)."""
    ids = {i.definition_id for i in model.instances if i.definition_name == module}
    found = {p.name: {"name": p.name, "type": p.type_text or "", "value": str(p.value or "")}
             for d in ids for p in model_index(model).params_by_def.get(d, ()) if not p.is_local}
    return [found[n] for n in sorted(found)]


def new_spec(model: DesignModel | None, root: Path, ip: str, instance: str | None = None,
             blocks_planned: list[str] | None = None, draft: dict[str, Any] | None = None) -> Path:
    """Create ``spec/<ip>/`` (spec.yaml + one file per written or table section). An existing spec is refused."""
    if not re.fullmatch(r"[A-Za-z0-9_-]+", ip):
        raise SpecError(f"'{ip}': a spec name has letters, digits, _ and - only")
    if ip.lower() == "ecr":
        raise SpecError("'ecr' is the folder of the ECRs: choose another name")
    folder = root / "spec" / ip
    if folder.exists() or any(p.name.lower() == ip.lower() for p in (root / "spec").glob("*")):   # also on Linux
        raise SpecError(f"{folder} already exists (names differing only in case count as the same): nothing written")
    version, sections = load_template(root)
    if draft is not None:   # a draft filled by the caller (import from design)
        model, module, blocks, data = None, ip, draft["blocks"], draft
    elif model is None:   # a new design: nothing to read, the lists are typed by hand
        data = draft_data(ip, blocks_planned or [], version)
        module, blocks = ip, data["blocks"]
    else:
        module, blocks, ports = _facts(model, instance or model.project.top)
        data = {"module": module, "instance": instance or model.project.top, "level": "ip", "template_version": version,
                "status": "draft", "blocks": blocks, "ports": ports, "history": []}
    (folder / "sections").mkdir(parents=True)
    (folder / "spec.yaml").write_text(dump(data) if model is None else yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    for s in sections:
        if s["type"] == "generated":
            continue
        text = f"# {s.get('title') or s['id']}\n\n"
        if s.get("guide"):
            text += f"<!-- {s['guide']} -->\n\n"
        if s.get("per_block"):   # one detail skeleton per direct sub-block; a leaf module describes itself
            for name, mod in [(b["name"], b["module"]) for b in blocks] or [(module, module)]:
                text += f"## {name} ({mod})\n\n" + "".join(f"### {h}\n\nTODO\n\n" for h in s["per_block"])
        cols = s.get("columns") or []
        if s["type"] == "table" and cols:
            text += "| " + " | ".join(map(str, cols)) + " |\n" + "|---" * len(cols) + "|\n"
        (folder / "sections" / f"{s['id']}.md").write_text(text, encoding="utf-8")
    return folder


def _load(root: Path, ip: str) -> tuple[Path, dict[str, Any]]:
    folder = root / "spec" / ip
    try:
        data = yaml.safe_load((folder / "spec.yaml").read_text(encoding="utf-8-sig"))
    except (OSError, yaml.YAMLError) as exc:
        raise SpecError(f"cannot read {folder / 'spec.yaml'}: {exc}") from exc
    if not isinstance(data, dict):
        raise SpecError(f"{folder / 'spec.yaml'} is empty or not a mapping")
    return folder, data


def _compare(model: DesignModel, data: dict[str, Any]) -> list[tuple[str, str, str, dict[str, Any] | None]]:
    """(kind, name, message, fact from RTL) for every difference between spec.yaml and the snapshot."""
    _module, blocks, ports = _facts(model, data.get("instance") or model.project.top)
    diffs: list[tuple[str, str, str, dict[str, Any] | None]] = []
    for kind, key, fields, facts in (("port", "ports", ("direction", "width"), ports),
                                     ("block", "blocks", ("module",), blocks)):
        have = {x["name"]: x for x in data.get(key) or []}
        for f in facts:
            old = have.pop(f["name"], None)
            if old is None:
                diffs.append((kind, f["name"], "in the RTL, not in the spec", f))
                continue
            what = [f"{n}: {old.get(n)} in spec, {f[n]} in RTL" for n in fields if str(old.get(n)) != str(f[n])]
            if old.get("state") == "planned":
                what.insert(0, "planned, now in the RTL")
            if what:
                diffs.append((kind, f["name"], "; ".join(what), f))
        for name, old in have.items():
            if old.get("state") != "planned":
                diffs.append((kind, name, "in the spec, not in the RTL", None))
    return diffs


def check_spec(model: DesignModel | None, root: Path, ip: str, strict: bool = False) -> list[str]:
    """Problems of spec/<ip>/: differences from the RTL, blocks to review, required sections not written."""
    folder, data = _load(root, ip)
    if model is None:
        out = draft_problems(data)
    else:
        out = [f"{kind} {name}: {msg}" for kind, name, msg, _f in _compare(model, data)]
    out += [f"block {b['name']}: needs review" for b in data.get("blocks") or [] if b.get("review") == "needs_review"]
    for s in spec_sections(root, data):
        if not s.get("required") or s["type"] == "generated":
            continue
        path = folder / "sections" / f"{s['id']}.md"
        text = path.read_text(encoding="utf-8-sig") if path.is_file() else ""
        text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
        body = [x for x in text.splitlines() if x.strip() and not x.startswith("#")]
        todo = sum(1 for x in body if x.strip() == "TODO")
        if todo:
            out.append(f"section {s['id']}: {todo} TODO left")
        elif not body:
            out.append(f"section {s['id']}: not written")
    return out + (_strict(folder, data) if strict else [])


def _strict(folder: Path, data: dict[str, Any]) -> list[str]:
    """For a sign-off: registers that collide, references and pictures that lead nowhere, ports with no description."""
    out = []
    path = folder / "sections" / "registers.md"
    if path.is_file():
        out += register_problems(path.read_text(encoding="utf-8-sig"))
    texts = {f.stem: f.read_text(encoding="utf-8-sig") for f in sorted((folder / "sections").glob("*.md"))}
    anchors = {a for t in texts.values() for a in re.findall(r"\{#([\w-]+)\}", t)} | {f"sec-{x}" for x in texts}
    anchors |= {f"sec-{s['id']}" for s in spec_sections(folder.parents[1], data)} | {"sec-history", "sec-ecr"}
    anchors |= {a for t in texts.values() for a in re.findall(r"\{\{include:[^#}]*#([\w-]+)", t)}
    for name, text in texts.items():
        text = re.sub(r"(?ms)^[ \t]*(`{3,}).*?^[ \t]*\1`*[ \t]*$", "", text)
        out += [f"section {name}: reference [@{a}] has no target" for a in re.findall(r"\[@([\w-]+)\]", text) if a not in anchors]
        out += [f"section {name}: picture {p} is missing" for p in re.findall(r"\]\((images/[^)\s]+)\)", text) if not (folder / p).is_file()]
    bare = [str(p.get("name")) for p in data.get("ports") or [] if not str(p.get("description") or "").strip()]
    if bare:
        out.append(f"{len(bare)} port(s) with no description: {', '.join(bare[:8])}{' ...' if len(bare) > 8 else ''}")
    return out


def refresh_spec(model: DesignModel, root: Path, ip: str) -> list[str]:
    """Bring the facts of spec.yaml up to date. Descriptions and section files are kept; nothing is deleted."""
    folder, data = _load(root, ip)
    if data.get("draft") and not data.get("instance"):
        raise SpecError(f"{ip} is a draft with no RTL yet: nothing to refresh from")
    done = []
    for kind, name, msg, fact in _compare(model, data):
        done.append(f"{kind} {name}: {msg}")
        items = data.get(kind + "s") or []
        data[kind + "s"] = items
        old = next((x for x in items if x["name"] == name), None)
        if fact is None:
            old["missing"] = True
        elif old is None:
            items.append({**fact, "review": "needs_review"} if kind == "block" else fact)
        else:
            old.update({k: v for k, v in fact.items() if k not in ("description", "review")})
            old.pop("missing", None)
            if kind == "block":
                old["review"] = "needs_review"
    if done:
        (folder / "spec.yaml").write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")
    return done