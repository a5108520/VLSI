import { useEffect, useState } from "react";
import { api } from "../api";

/* File > Connect to Server: open the GUI of a SoC Builder server on another machine (the design data stays there).
   By URL (a tunnel you opened yourself, or a reachable host) or through an SSH tunnel this app opens (key-based login),
   optionally starting `socbuilder serve` on the remote side in the same session. */
/* eslint-disable @typescript-eslint/no-explicit-any */

interface Saved { label: string; url?: string; user?: string; host?: string; remote_port?: number; command?: string }
const KEY = "socbuilder.servers";
const loadSaved = (): Saved[] => { try { return JSON.parse(localStorage.getItem(KEY) ?? "[]"); } catch { return []; } };
const remember = (s: Saved) => localStorage.setItem(KEY, JSON.stringify([s, ...loadSaved().filter((x) => x.label !== s.label)].slice(0, 8)));

/** Navigate this window to a remote server's GUI; it shows a "back" link to this (local) one. */
export function openRemote(url: string, label: string) {
  const here = window.location.origin + window.location.pathname;
  window.location.href = `${url.replace(/\/$/, "")}/?from=${encodeURIComponent(here)}&remote=${encodeURIComponent(label)}`;
}

export function RemoteDialog({ onClose }: { onClose: () => void }) {
  const [mode, setMode] = useState<"ssh" | "url">("ssh");
  const [url, setUrl] = useState("http://127.0.0.1:8765");
  const [user, setUser] = useState("");
  const [host, setHost] = useState("");
  const [rport, setRport] = useState("8765");
  const [lport, setLport] = useState("");
  const [cmd, setCmd] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [ok, setOk] = useState<any>(null);
  const [tunnels, setTunnels] = useState<any[]>([]);
  const [saved, setSaved] = useState<Saved[]>(loadSaved());
  const refresh = () => api.tunnels().then(setTunnels).catch(() => setTunnels([]));
  useEffect(() => { refresh(); }, []);

  const check = () => {
    setBusy(true); setErr(null); setOk(null);
    api.remoteCheck(url).then((r) => { setOk(r); remember({ label: url, url }); setSaved(loadSaved()); }).catch((e) => setErr(e.message)).finally(() => setBusy(false));
  };
  const tunnel = () => {
    setBusy(true); setErr(null); setOk(null);
    api.openTunnel({ user: user.trim(), host: host.trim(), remote_port: Number(rport) || 8765, local_port: lport ? Number(lport) : null, command: cmd.trim() || null })
      .then((r) => {
        if (r.state === "open") { setOk({ ...r.server, url: r.url, label: `${user ? user + "@" : ""}${host}` }); remember({ label: `${user ? user + "@" : ""}${host}:${rport}`, user, host, remote_port: Number(rport), command: cmd }); setSaved(loadSaved()); }
        else setErr(r.message || `tunnel ${r.state}`);
        refresh();
      }).catch((e) => setErr(e.message)).finally(() => setBusy(false));
  };
  const target = `${user ? user + "@" : ""}${host || "host"}`;
  return (
    <div className="xmodal-bg" onClick={busy ? undefined : onClose}>
      <div className="xmodal dlg rdlg" data-testid="remote-dialog" role="dialog" onClick={(e) => e.stopPropagation()}>
        <div className="dlg-head"><h4>Connect to Server</h4><button data-testid="dlg-close" onClick={onClose}>✕</button></div>
        <div className="muted dlg-sub">Open the GUI of a SoC Builder server on another machine: the design data stays there (run
          <code> socbuilder serve --project project.yaml --port 8765</code> on it). This window then shows the remote design; a link brings you back.</div>
        <div className="xrow">
          <button data-testid="rm-mode-ssh" className={mode === "ssh" ? "primary" : ""} onClick={() => setMode("ssh")}>SSH tunnel</button>
          <button data-testid="rm-mode-url" className={mode === "url" ? "primary" : ""} onClick={() => setMode("url")}>URL</button>
        </div>
        {mode === "ssh" ? <>
          <div className="xrow"><label>User</label><input data-testid="rm-user" style={{ width: 120 }} value={user} placeholder="(ssh default)" onChange={(e) => setUser(e.target.value)} />
            <label>Host</label><input data-testid="rm-host" value={host} placeholder="linux-server.example" onChange={(e) => setHost(e.target.value)} />
            <label>Remote port</label><input data-testid="rm-rport" style={{ width: 70 }} value={rport} onChange={(e) => setRport(e.target.value)} />
            <label>Local port</label><input style={{ width: 70 }} value={lport} placeholder="auto" onChange={(e) => setLport(e.target.value)} /></div>
          <div className="xrow"><label>Remote command</label>
            <input data-testid="rm-cmd" value={cmd} onChange={(e) => setCmd(e.target.value)}
                   placeholder={`optional: cd /proj/my_soc && socbuilder serve --project project.yaml --port ${rport || 8765}`} /></div>
          <div className="muted small">Runs <code>ssh -N -L &lt;local&gt;:127.0.0.1:{rport || 8765} {target}</code> (key-based login: <code>ssh-keygen</code>,
            then <code>ssh-copy-id {target}</code>). With a remote command, the server runs only while the tunnel is open.</div>
          <div className="dlg-actions"><button className="primary" data-testid="rm-connect" disabled={busy || !host.trim()} onClick={tunnel}>{busy ? "Connecting…" : "Connect"}</button></div>
        </> : <>
          <div className="xrow"><label>URL</label><input data-testid="rm-url" value={url} onChange={(e) => setUrl(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") check(); }} />
            <button className="primary" data-testid="rm-check" disabled={busy} onClick={check}>{busy ? "Checking…" : "Check"}</button></div>
          <div className="muted small">A tunnel opened in a terminal (<code>ssh -N -L 8765:127.0.0.1:8765 user@host</code> → <code>http://127.0.0.1:8765</code>),
            VS Code port forwarding, or a host the network lets you reach.</div>
        </>}
        {err && <div className="xnote bad" data-testid="rm-error" style={{ whiteSpace: "pre-wrap" }}>{err}</div>}
        {ok && <div className="xnote ok" data-testid="rm-ok">
          SoC Builder {ok.version} at <code>{ok.url}</code>: project <b>{ok.project ?? "(no design)"}</b>{ok.top ? `, top ${ok.top}` : ""}
          {ok.local_version && ok.version !== ok.local_version && <div className="small">Note: the remote version {ok.version} differs from this one ({ok.local_version}).</div>}
          <div className="dlg-actions"><button className="primary" data-testid="rm-open" onClick={() => openRemote(ok.url, ok.label ?? ok.url)}>Open remote design</button></div>
        </div>}
        {tunnels.length > 0 && <>
          <div className="xtable-title">Tunnels opened by this app</div>
          {tunnels.map((t) => <div key={t.id} className="card-row small" data-testid={`rm-tunnel-${t.id}`}>
            <b>{t.user ? t.user + "@" : ""}{t.host}:{t.remote_port}</b> → <code>{t.url}</code> <span className="muted">{t.state}</span> {t.message && <span className="muted">· {t.message}</span>}
            {t.state === "open" && <button className="small" onClick={() => openRemote(t.url, `${t.user ? t.user + "@" : ""}${t.host}`)}>Open</button>}
            {(t.state === "open" || t.state === "starting") && <button className="small" onClick={() => api.closeTunnel(t.id).then(refresh)}>Close</button>}
          </div>)}
        </>}
        {saved.length > 0 && <>
          <div className="xtable-title">Recent servers</div>
          {saved.map((s) => <div key={s.label} className="card-row small"><a href="#" onClick={(e) => {
            e.preventDefault();
            if (s.url) { setMode("url"); setUrl(s.url); } else { setMode("ssh"); setUser(s.user ?? ""); setHost(s.host ?? ""); setRport(String(s.remote_port ?? 8765)); setCmd(s.command ?? ""); }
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
