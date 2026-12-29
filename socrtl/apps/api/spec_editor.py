"""A local spec editor that needs no compiled design: text on the left, the exported page on the right."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

import yaml
from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from socrtl.services.spec_export import render_spec
from socrtl.services.spec_service import SpecError, add_section, remove_section, spec_sections

SPEC_FILE = "spec.yaml"
_NAME = r"^[A-Za-z0-9_-]+$"


class SaveIn(BaseModel):
    id: str
    text: str
    version: str


class SectionIn(BaseModel):
    id: str = Field(pattern=_NAME)
    title: str = ""


def create_app(root: Path, ip: str) -> FastAPI:
    folder = root / "spec" / ip
    if not re.fullmatch(_NAME, ip) or not (folder / SPEC_FILE).is_file():
        raise SpecError(f"no spec '{ip}' in {root / 'spec'}")
    app = FastAPI()
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"])

    def data() -> dict:
        try:
            loaded = yaml.safe_load((folder / SPEC_FILE).read_text(encoding="utf-8-sig"))
        except yaml.YAMLError as exc:
            raise SpecError(f"{SPEC_FILE}: {exc}") from exc
        if not isinstance(loaded, dict):
            raise SpecError(f"{SPEC_FILE} is empty or not a mapping")
        return loaded

    def path_of(fid: str) -> Path:
        if fid == SPEC_FILE:
            return folder / SPEC_FILE
        if fid not in {s["id"] for s in spec_sections(root, data())}:
            raise SpecError(f"no section '{fid}'")
        return folder / "sections" / f"{fid}.md"

    def read(path: Path) -> tuple[str, str]:
        text = path.read_text(encoding="utf-8-sig") if path.is_file() else ""
        return text, hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]

    def guard(action):
        try:
            return action()
        except (SpecError, OSError) as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.get("/", response_class=HTMLResponse)
    def page() -> str:
        return PAGE.replace("__IP__", ip)

    @app.get("/api/files")
    def files() -> list[dict]:
        def run():
            try:
                sections = spec_sections(root, data())
            except SpecError:          # a broken spec.yaml must still be editable
                sections = []
            return [{"id": SPEC_FILE, "title": "Ports, blocks, connections"}] + [
                {"id": s["id"], "title": s.get("title") or s["id"]} for s in sections]
        return guard(run)

    @app.get("/api/file")
    def file(id: str) -> dict:
        def run():
            text, version = read(path_of(id))
            return {"text": text, "version": version}
        return guard(run)

    @app.post("/api/file")
    def save(b: SaveIn) -> dict:
        def run():
            path = path_of(b.id)
            if read(path)[1] != b.version:
                raise SpecError(f"{path.name} changed on disk: copy your text, then reopen it")
            if b.id == SPEC_FILE:
                try:
                    ok = isinstance(yaml.safe_load(b.text), dict)
                except yaml.YAMLError as exc:
                    raise SpecError(f"not saved, {exc}") from exc
                if not ok:
                    raise SpecError("not saved: spec.yaml must be a mapping")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(b.text, encoding="utf-8")
            return {"version": read(path)[1]}
        return guard(run)

    @app.post("/api/section/add")
    def add(b: SectionIn) -> dict:
        return guard(lambda: add_section(root, ip, b.id, b.title) or {"ok": True})

    @app.post("/api/section/remove")
    def remove(b: SectionIn) -> dict:
        return guard(lambda: remove_section(root, ip, b.id) or {"ok": True})

    @app.get("/preview", response_class=HTMLResponse)
    def preview() -> str:
        return guard(lambda: render_spec(None, root, ip))

    return app


PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><title>__IP__ - spec editor</title>
<style>
body{margin:0;height:100vh;display:flex;font:13px "Segoe UI",Arial,sans-serif;color:#1a1a1a}
nav{width:230px;border-right:1px solid #c9d1dc;overflow:auto;padding:8px}
nav div{display:flex;align-items:center;border-radius:4px}nav div.on{background:#e9eef4}
nav a{flex:1;padding:5px 6px;cursor:pointer}nav button{border:0;background:none;cursor:pointer;color:#64748b}
main{flex:1;display:flex;flex-direction:column;min-width:0;border-right:1px solid #c9d1dc}
header{display:flex;gap:8px;align-items:center;padding:6px 8px;border-bottom:1px solid #c9d1dc}
textarea{flex:1;border:0;outline:0;resize:none;padding:10px;font:13px/1.5 Consolas,monospace}
iframe{flex:1.3;border:0}#msg{color:#b42318}
</style></head><body>
<nav><div id="list" style="display:block"></div><p><button id="add">+ Add section</button></p></nav>
<main><header><button id="save">Save (Ctrl+S)</button><button data-f="fsm">+ FSM</button>
<button data-f="timing">+ Timing</button><span id="msg"></span></header><textarea id="text" spellcheck="true"></textarea></main>
<iframe id="view" title="Preview"></iframe>
<script>
const $=id=>document.getElementById(id);let cur=null,version="",saved="";
const FIG={fsm:"\\n```fsm\\nIDLE -> RUN : start\\nRUN -> IDLE : done\\n```\\n",timing:"\\n```timing\\nclk : clock 4\\nreq : 0 1 1 0\\n```\\n"};
async function api(url,body){const r=await fetch(url,body&&{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});
 const j=await r.json();if(!r.ok){$("msg").textContent=j.detail;throw new Error(j.detail)}$("msg").textContent="";return j}
const preview=()=>{$("view").src="/preview?t="+Date.now()};
const leave=()=>$("text").value===saved||confirm("Discard unsaved changes?");
async function open_(id){const f=await api("/api/file?id="+encodeURIComponent(id));cur=id;version=f.version;
 $("text").value=f.text;saved=$("text").value;list()}
async function list(){const files=await api("/api/files");$("list").replaceChildren(...files.map(f=>{
 const d=document.createElement("div"),a=document.createElement("a");a.textContent=f.title;d.append(a);
 d.className=f.id===cur?"on":"";a.onclick=()=>leave()&&open_(f.id);
 if(f.id!=="spec.yaml"){const x=document.createElement("button");x.textContent="\\u2715";x.title="Remove (the text file is kept)";
  x.onclick=async()=>{if(!confirm("Remove section "+f.title+"? Its text file is kept."))return;
   await api("/api/section/remove",{id:f.id});if(cur===f.id){saved=$("text").value;await open_("spec.yaml")}else list();preview()};d.append(x)}
 return d}))}
async function save(){const r=await api("/api/file",{id:cur,text:$("text").value,version});version=r.version;
 saved=$("text").value;list();preview()}
$("save").onclick=save;
document.onkeydown=e=>{if((e.ctrlKey||e.metaKey)&&e.key==="s"){e.preventDefault();save()}};
document.querySelectorAll("[data-f]").forEach(b=>b.onclick=()=>{if(cur!=="spec.yaml")$("text").setRangeText(FIG[b.dataset.f])});
$("add").onclick=async()=>{const title=prompt("Section title");if(!title)return;
 const id=title.toLowerCase().replace(/[^a-z0-9]+/g,"-").replace(/^-|-$/g,"");
 await api("/api/section/add",{id,title});if(leave())await open_(id);else list();preview()};
window.onbeforeunload=e=>{if($("text").value!==saved)e.preventDefault()};
open_("spec.yaml").then(preview);
</script></body></html>
"""