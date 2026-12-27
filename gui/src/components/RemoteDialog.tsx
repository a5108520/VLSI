import { useEffect, useRef, useState } from "react";
import { api } from "../api";

/* File > Connect to Server: open a design that lives on a Linux server, in one step. The user gives the host and the
   project.yaml path there; this app starts SoC Builder on the server over SSH (key-based login), forwards a local port to it
   and switches the window to it. The server side lives as long as that SSH session. By URL: a server reachable some other way. */
/* eslint-disable @typescript-eslint/no-explicit-any */

interface Saved { label: string; url?: string; user?: string; host?: string; project?: string; socbuilder?: string; folder?: string }
const KEY = "socbuilder.servers";
const loadSaved = (): Saved[] => { try { return JSON.parse(localStorage.getItem(KEY) ?? "[]"); } catch { return []; } };
const remember = (s: Saved) => localStorage.setItem(KEY, JSON.stringify([s, ...loadSaved().filter((x) => x.label !== s.label)].slice(0, 8)));

/** Navigate this window to a remote server's GUI; it shows a "back" link to this (local) one. */
export function openRemote(url: string, label: string) {
  const here = window.location.origin + window.location.pathname;
  window.location.href = `${url.replace(/\/$/, "")}/?from=${encodeURIComponent(here)}&remote=${encodeURIComponent(label)}`;
}

export function RemoteDialog({ onClose }: { onClose: () => void }) {
  const [mode, setMode] = useState<"server" | "url">("server");
  const [host, setHost] = useState("");
  const [user, setUser] = useState("");
  const [project, setProject] = useState("");
  const [sb, setSb] = useState("");            // "" = nothing installed on the server: the app copies SoC Builder there
  const [folder, setFolder] = useState("");
  const [url, setUrl] = useState("http://127.0.0.1:8765");
  const [busy, setBusy] = useState(false);
  const [progress, setProgress] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [ok, setOk] = useState<any>(null);
  const [tunnels, setTunnels] = useState<any[]>([]);
  const [saved, setSaved] = useState<Saved[]>(loadSaved());
  const [vhdlWarn, setVhdlWarn] = useState<{ url: string; label: string } | null>(null);
  const poll = useRef<number | null>(null);
  const activeTid = useRef<string | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const cancelled = useRef(false);
  const refresh = () => api.tunnels().then(setTunnels).catch(() => setTunnels([]));
  useEffect(() => {
    refresh();
    return () => {
      if (poll.current) window.clearInterval(poll.current);
      abortRef.current?.abort();
      abortRef.current = null;
    };
  }, []);
  const label = `${user ? user + "@" : ""}${host}`;
  // a message belongs to the tab it came from (a By URL check error must not show under the SSH form)
  const switchMode = (m: "server" | "url") => { if (busy) return; setMode(m); setErr(null); setOk(null); setProgress(null); setVhdlWarn(null); };

  const cancelConnect = () => {
    cancelled.current = true;
    abortRef.current?.abort();
    abortRef.current = null;
    if (poll.current) { window.clearInterval(poll.current); poll.current = null; }
    const tid = activeTid.current;
    activeTid.current = null;
    setBusy(false);
    setProgress(null);
    setErr("Connection cancelled.");
    if (tid) api.closeTunnel(tid).then(refresh).catch(() => undefined);
  };

  const connect = () => {
    cancelled.current = false;
    activeTid.current = null;
    abortRef.current?.abort();
    const ac = new AbortController();
    abortRef.current = ac;
    setBusy(true); setErr(null); setOk(null); setVhdlWarn(null); setProgress(`Starting SoC Builder on ${host}…`);
    const done = (t: any) => {
      if (poll.current) { window.clearInterval(poll.current); poll.current = null; }
      activeTid.current = null;
      if (abortRef.current === ac) abortRef.current = null;
      if (cancelled.current || ac.signal.aborted) return;
      setBusy(false); refresh();
      if (t.state === "open") {
        remember({ label: `${label}:${project}`, host, user, project, socbuilder: sb, folder }); setSaved(loadSaved());
        if (t.vhdl === "unavailable") {
          setProgress(null);
          setVhdlWarn({ url: t.url, label });
          return;
        }
        setProgress("Connected - opening the remote design…");
        openRemote(t.url, label);
      } else { setProgress(null); setErr(t.message || `connection ${t.state}`); }
    };
    api.remoteConnect({ host: host.trim(), user: user.trim(), project: project.trim(), socbuilder: sb.trim(), folder: folder.trim() }, ac.signal)
      .then((t) => {
        if (cancelled.current || ac.signal.aborted) {
          if (t?.id) api.closeTunnel(t.id).then(refresh).catch(() => undefined);
          return;
        }
        if (t?.id) activeTid.current = t.id;
        if (t.state !== "starting") { done(t); return; }
        setProgress(t.message || "working on the server…");
        poll.current = window.setInterval(() => {   // the first compile can take minutes: follow the server's output
          if (cancelled.current || ac.signal.aborted) return;
          api.tunnels().then((ts) => {
            if (cancelled.current || ac.signal.aborted) return;
            const x = ts.find((y) => y.id === t.id);
            if (!x) return;
            if (x.state === "starting") setProgress(x.message); else done(x);
          }).catch(() => undefined);
        }, 2000);
      }).catch((e) => {
        if (abortRef.current === ac) abortRef.current = null;
        if (!cancelled.current && !ac.signal.aborted && e?.name !== "AbortError") {
          setBusy(false); setProgress(null); setErr(e.message);
        }
      });
  };
  const check = () => {
    cancelled.current = false;
    abortRef.current?.abort();
    const ac = new AbortController();
    abortRef.current = ac;
    setBusy(true); setErr(null); setOk(null);
    api.remoteCheck(url, ac.signal)
      .then((r) => {
        if (cancelled.current || ac.signal.aborted) return;
        setOk(r); remember({ label: url, url }); setSaved(loadSaved());
      })
      .catch((e) => {
        if (!cancelled.current && !ac.signal.aborted && e?.name !== "AbortError") setErr(e.message);
      })
      .finally(() => {
        if (abortRef.current === ac) abortRef.current = null;
        if (!cancelled.current && !ac.signal.aborted) setBusy(false);
      });
  };
  return (
    <div className="xmodal-bg" onClick={busy ? undefined : onClose}>
      <div className="xmodal dlg rdlg" data-testid="remote-dialog" role="dialog" onClick={(e) => e.stopPropagation()}>
        <div className="dlg-head"><h4>Connect to Server</h4><button data-testid="dlg-close" onClick={onClose}>✕</button></div>
        <div className="xrow">
          <button data-testid="rm-mode-server" className={mode === "server" ? "primary" : ""} onClick={() => switchMode("server")}>Linux server (SSH)</button>
          <button data-testid="rm-mode-url" className={mode === "url" ? "primary" : ""} onClick={() => switchMode("url")}>By URL</button>
        </div>
        {mode === "server" ? <>
          <div className="muted dlg-sub">Open a design that lives on a Linux server. Give the server and the path of its <code>project.yaml</code> there:
            this app starts SoC Builder on the server for you and this window shows the design. Nothing has to be installed on the
            server: like VS Code, the first connection copies SoC Builder into your home there (<code>~/.socbuilder-server</code>, about
            350 MB, once; after an update of this app only the new version, a few MB). The design is compiled there on the first open
            and reused afterwards. It stops when you close it or this app.</div>
          <div className="xrow"><label>Server</label><input data-testid="rm-host" value={host} placeholder="linux-srv01" onChange={(e) => setHost(e.target.value)} />
            <label>User</label><input data-testid="rm-user" style={{ width: 120 }} value={user} placeholder="(same as here)" onChange={(e) => setUser(e.target.value)} /></div>
          <div className="xrow"><label>Project</label>
            <input data-testid="rm-project" value={project} placeholder="/proj/my_soc/project.yaml  (path on the server)" onChange={(e) => setProject(e.target.value)}
                   onKeyDown={(e) => { if (e.key === "Enter" && host.trim() && project.trim() && !busy) connect(); }} /></div>
          <details className="small"><summary className="muted">Advanced</summary>
            <div className="xrow"><label>Folder on the server</label><input data-testid="rm-folder" value={folder} onChange={(e) => setFolder(e.target.value)}
              placeholder="~/.socbuilder-server" title="Where the copy of SoC Builder goes (e.g. a project disk if your home is small)" /></div>
            <div className="xrow"><label>Installed SoC Builder</label><input data-testid="rm-socbuilder" value={sb} onChange={(e) => setSb(e.target.value)}
              placeholder="(empty: copy it automatically)" title="Only if SoC Builder is already installed on the server and you want that one: its command or full path" /></div>
          </details>
          <div className="muted small">Needs, once: an SSH key login to the server. In PowerShell: <code>ssh-keygen -t rsa -b 4096</code> (Enter to accept; RSA works with old and new servers), then
            <code>type $env:USERPROFILE\.ssh\id_rsa.pub | ssh {label || "user@server"} "cat &gt;&gt; ~/.ssh/authorized_keys"</code>.
            Any x86_64 Linux server (RHEL / Alma / Rocky 7, 8, 9, ...): SoC Builder brings everything it needs, including VHDL.</div>
          <div className="dlg-actions">
            <button className="primary" data-testid="rm-connect" disabled={busy || !host.trim() || !project.trim()} onClick={connect}>
              {busy ? "Connecting…" : "Connect"}</button>
            {busy && <button data-testid="rm-cancel" onClick={cancelConnect}>Cancel</button>}
          </div>
          {progress && <div className="xnote info" data-testid="rm-progress">{progress}</div>}
          {vhdlWarn && <div className="xnote warn" data-testid="rm-vhdl-warn">
            Connected to <b>{vhdlWarn.label}</b>, but <b>VHDL (GHDL) is unavailable</b> on that server (SystemVerilog designs still work).
            <div className="dlg-actions"><button className="primary" data-testid="rm-open-anyway" onClick={() => openRemote(vhdlWarn.url, vhdlWarn.label)}>Open remote design</button></div>
          </div>}
        </> : <>
          <div className="muted dlg-sub">A SoC Builder server you can already reach (an SSH tunnel you opened, VS Code port forwarding, a reachable host).</div>
          <div className="xrow"><label>URL</label><input data-testid="rm-url" value={url} onChange={(e) => setUrl(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter" && !busy) check(); }} />
            <button className="primary" data-testid="rm-check" disabled={busy} onClick={check}>{busy ? "Checking…" : "Check"}</button>
            {busy && <button data-testid="rm-cancel" onClick={cancelConnect}>Cancel</button>}</div>
        </>}
        {err && <div className="xnote bad" data-testid="rm-error" style={{ whiteSpace: "pre-wrap" }}>{err}</div>}
        {ok && <div className="xnote ok" data-testid="rm-ok">
          SoC Builder {ok.version} at <code>{ok.url}</code>: project <b>{ok.project ?? "(no design)"}</b>{ok.top ? `, top ${ok.top}` : ""}
          {ok.local_version && ok.version !== ok.local_version && <div className="small">Note: the remote version {ok.version} differs from this one ({ok.local_version}).</div>}
          <div className="dlg-actions"><button className="primary" data-testid="rm-open" onClick={() => openRemote(ok.url, ok.url)}>Open remote design</button></div>
        </div>}
        {tunnels.some((t) => t.state === "open" || t.state === "starting") && <>
          <div className="xtable-title">Open connections</div>
          {tunnels.filter((t) => t.state === "open" || t.state === "starting").map((t) => <div key={t.id} className="card-row small" data-testid={`rm-tunnel-${t.id}`}>
            <b>{t.user ? t.user + "@" : ""}{t.host}</b> {t.project && <code>{t.project}</code>} <span className="muted">{t.state}</span>
            {t.vhdl === "unavailable" && <span className="bad small" data-testid="rm-tunnel-vhdl-warn" title="GHDL/VHDL could not load on this server"> (VHDL unavailable)</span>}
            {t.state === "open" && <button className="small" onClick={() => openRemote(t.url, `${t.user ? t.user + "@" : ""}${t.host}`)}>Open</button>}
            <button className="small" onClick={() => api.closeTunnel(t.id).then(refresh)}>Disconnect</button>
          </div>)}
        </>}
        {saved.length > 0 && <>
          <div className="xtable-title">Recent</div>
          {saved.map((s) => <div key={s.label} className="card-row small"><a href="#" data-testid="rm-recent" onClick={(e) => {
            e.preventDefault();
            if (s.url) { switchMode("url"); setUrl(s.url); } else { switchMode("server"); setHost(s.host ?? ""); setUser(s.user ?? ""); setProject(s.project ?? ""); setSb(s.socbuilder && s.socbuilder !== "socbuilder" ? s.socbuilder : ""); setFolder(s.folder ?? ""); }
          }}>{s.label}</a></div>)}
        </>}
      </div>
    </div>
  );
}

/** Banner on a remote server's GUI opened through Connect to Server: which server, and the way back. */
export function RemoteBanner() {
  const p = new URLSearchParams(window.location.search);
  const from = p.get("from") ?? sessionStorage.getItem("socbuilder.from");
  const label = p.get("remote") ?? sessionStorage.getItem("socbuilder.remote");
  useEffect(() => { if (p.get("from")) { sessionStorage.setItem("socbuilder.from", p.get("from")!); sessionStorage.setItem("socbuilder.remote", p.get("remote") ?? ""); } });  // eslint-disable-line react-hooks/exhaustive-deps
  if (!from) return null;
  return <span className="remote-banner" data-testid="remote-banner" title={`This window shows the design served by ${window.location.origin}`}>
    remote: <b>{label || window.location.host}</b> <a href={from} data-testid="remote-back"
      onClick={() => { sessionStorage.removeItem("socbuilder.from"); sessionStorage.removeItem("socbuilder.remote"); }}>← back to local</a></span>;
}
