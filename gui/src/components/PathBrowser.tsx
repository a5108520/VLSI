import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api";
import type { FsBrowseResult } from "../types";

export interface PathPickInfo {
  relPath: string | null;
  projectRoot: string | null;
}

export interface PathBrowserProps {
  mode: "dir" | "file";
  exts?: string[];
  title: string;
  subtitle?: string;
  initialPath?: string;
  confirmLabel?: string;
  onPick: (path: string, info?: PathPickInfo) => void;
  onClose: () => void;
}

function normPosix(p: string): string {
  const s = p.replace(/\\/g, "/");
  return s.length > 1 && s.endsWith("/") && !/^[A-Za-z]:\/$/.test(s) ? s.replace(/\/+$/, "") : s;
}

/** If ``fullPath`` is inside ``projectRoot``, return its project-relative POSIX path (or "." when equal); else null. */
export function toDisplayRelPath(fullPath: string, projectRoot?: string | null): string | null {
  if (!fullPath || !projectRoot) return null;
  const fp = normPosix(fullPath);
  const pr = normPosix(projectRoot);
  const winDrive = /^[A-Za-z]:\//.test(pr);
  const fpCmp = winDrive ? fp.toLowerCase() : fp;
  const prCmp = winDrive ? pr.toLowerCase() : pr;
  if (fpCmp === prCmp) return ".";
  const prefix = prCmp.endsWith("/") ? prCmp : prCmp + "/";
  if (fpCmp.startsWith(prefix)) return fp.slice(prefix.length);
  return null;
}

/** Return the project-relative POSIX path when ``fullPath`` is inside ``projectRoot``; otherwise the normalized path. */
export function relOrFullPath(fullPath: string, projectRoot?: string | null): string {
  const rel = toDisplayRelPath(fullPath, projectRoot);
  return rel !== null ? rel : normPosix(fullPath);
}

/** Reusable on-app disk file/folder browser backed by GET /api/fs/browse (works locally and over SSH). */
export function PathBrowser({
  mode,
  exts,
  title,
  subtitle,
  initialPath,
  confirmLabel,
  onPick,
  onClose,
}: PathBrowserProps) {
  const [data, setData] = useState<FsBrowseResult | null>(null);
  const [typed, setTyped] = useState(initialPath ?? "");
  const [filter, setFilter] = useState("");
  const [selected, setSelected] = useState<{ kind: "dir" | "file"; path: string } | null>(null);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const seq = useRef(0);
  const pathInputRef = useRef<HTMLInputElement>(null);

  const extsKey = (exts ?? []).join(",");

  const go = useCallback(
    (target?: string) => {
      const n = ++seq.current;
      setLoading(true);
      setErr(null);
      api
        .fsBrowse({ path: target || undefined, mode, exts })
        .then((res) => {
          if (n !== seq.current) return;
          setData(res);
          setTyped(res.path);
          setSelected(null);
          setFilter("");
        })
        .catch((e) => {
          if (n !== seq.current) return;
          setErr(e instanceof Error ? e.message : String(e));
        })
        .finally(() => {
          if (n === seq.current) setLoading(false);
        });
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [mode, extsKey],
  );

  useEffect(() => {
    go(initialPath);
  }, [go, initialPath]);

  const filteredDirs = useMemo(() => {
    const dirs = data?.dirs ?? [];
    const q = filter.trim().toLowerCase();
    return q ? dirs.filter((d) => d.name.toLowerCase().includes(q) || (d.hint ?? "").toLowerCase().includes(q)) : dirs;
  }, [data, filter]);

  const filteredFiles = useMemo(() => {
    const files = data?.files ?? [];
    const q = filter.trim().toLowerCase();
    return q ? files.filter((f) => f.name.toLowerCase().includes(q)) : files;
  }, [data, filter]);

  const candidatePath = useMemo(() => {
    if (mode === "dir") {
      if (selected?.kind === "dir") return selected.path;
      return data?.path ?? "";
    }
    return selected?.kind === "file" ? selected.path : "";
  }, [mode, selected, data]);

  const relHint = useMemo(
    () => toDisplayRelPath(candidatePath, data?.project_root),
    [candidatePath, data?.project_root],
  );

  const confirm = useCallback(
    (overridePath?: string) => {
      const chosen = overridePath ?? candidatePath;
      if (!chosen) return;
      onPick(chosen, {
        relPath: toDisplayRelPath(chosen, data?.project_root),
        projectRoot: data?.project_root ?? null,
      });
    },
    [candidatePath, data?.project_root, onPick],
  );

  // Capture-phase keyboard handler so Escape only closes PathBrowser (not an enclosing dialog)
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        e.stopPropagation();
        e.stopImmediatePropagation();
        onClose();
        return;
      }
      if (e.key === "Enter") {
        const active = document.activeElement;
        if (active === pathInputRef.current) return;
        if (active && active.tagName === "BUTTON") return;
        if (mode === "file" && selected?.kind === "dir") {
          e.preventDefault();
          e.stopPropagation();
          go(selected.path);
          return;
        }
        if (candidatePath) {
          e.preventDefault();
          e.stopPropagation();
          confirm();
        }
      }
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [onClose, mode, selected, go, candidatePath, confirm]);

  const btnLabel = confirmLabel ?? (mode === "dir" ? "Select folder" : "Select file");

  return (
    <div className="xmodal-bg pb-modal-bg" data-testid="path-browser-bg" onClick={onClose}>
      <div
        className="xmodal dlg pb-dlg"
        role="dialog"
        aria-label={title}
        data-testid="path-browser"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="dlg-head">
          <h4>{title}</h4>
          <button data-testid="pb-dlg-close" title="Close (Esc)" onClick={onClose}>
            ✕
          </button>
        </div>
        {subtitle && <div className="muted dlg-sub">{subtitle}</div>}

        <div className="pd-path pb-nav">
          {!!data?.roots.length && (
            <select
              value=""
              data-testid="pb-roots"
              title="Jump to home or drive root"
              onChange={(e) => {
                if (e.target.value) go(e.target.value);
              }}
            >
              <option value="">⌂</option>
              {data.roots.map((r) => (
                <option key={r} value={r}>
                  {r}
                </option>
              ))}
            </select>
          )}
          <button
            data-testid="pb-up"
            disabled={!data?.parent || loading}
            title="Up one folder (..)"
            onClick={() => data?.parent && go(data.parent)}
          >
            ↑ ..
          </button>
          {data?.project_root && (
            <button
              data-testid="pb-project"
              disabled={loading}
              title={`Jump to project root: ${data.project_root}`}
              onClick={() => go(data.project_root!)}
            >
              Project
            </button>
          )}
          <input
            ref={pathInputRef}
            data-testid="pb-path"
            value={typed}
            placeholder="Path on server (~, relative, or absolute)"
            onChange={(e) => setTyped(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                e.preventDefault();
                e.stopPropagation();
                go(typed);
              }
            }}
          />
          <button data-testid="pb-go" disabled={loading || !typed.trim()} onClick={() => go(typed)}>
            Go
          </button>
        </div>

        <div className="pb-filter-row">
          <input
            data-testid="pb-filter-input"
            value={filter}
            placeholder={`Filter entries in this folder${exts?.length ? ` (${exts.join(", ")})` : ""}…`}
            onChange={(e) => setFilter(e.target.value)}
          />
          {loading && <span className="muted small">loading…</span>}
        </div>

        {err && (
          <div className="error small" data-testid="pb-error">
            {err}
          </div>
        )}

        <div className="rc-browse pb-entries" data-testid="pb-entries">
          {data?.parent && (
            <div
              className="rc-entry pb-entry"
              data-testid="pb-entry-up"
              onClick={() => go(data.parent!)}
            >
              ↑ ..
            </div>
          )}
          {filteredDirs.map((d) => {
            const isSel = selected?.kind === "dir" && selected.path === d.path;
            return (
              <div
                key={`d:${d.path}`}
                className={`rc-entry pb-entry${isSel ? " sel" : ""}`}
                data-testid={`pb-dir-${d.name}`}
                title={`${d.path} — click to select, double-click to open`}
                onClick={() => setSelected({ kind: "dir", path: d.path })}
                onDoubleClick={() => go(d.path)}
              >
                <span className="pb-entry-name">📁 {d.name}</span>
                {d.hint && <span className="pb-hint">{d.hint}</span>}
              </div>
            );
          })}
          {mode === "file" &&
            filteredFiles.map((f) => {
              const isSel = selected?.kind === "file" && selected.path === f.path;
              return (
                <div
                  key={`f:${f.path}`}
                  className={`rc-entry rc-file pb-entry pb-file${isSel ? " sel" : ""}`}
                  data-testid={`pb-file-${f.name}`}
                  title={`${f.path} — click to select, double-click to confirm`}
                  onClick={() => setSelected({ kind: "file", path: f.path })}
                  onDoubleClick={() => confirm(f.path)}
                >
                  <span className="pb-entry-name">📄 {f.name}</span>
                </div>
              );
            })}
          {data && !filteredDirs.length && (mode === "dir" || !filteredFiles.length) && (
            <div className="muted small pb-empty">
              {filter.trim()
                ? "No entries match the filter."
                : mode === "file" && exts?.length
                  ? `No folders or ${exts.join(" / ")} files here.`
                  : "Empty folder."}
            </div>
          )}
        </div>

        <div className="pb-footer">
          <div className="pb-picked" data-testid="pb-picked" title={candidatePath || undefined}>
            {candidatePath ? (
              <>
                <code>{relHint !== null ? relHint : candidatePath}</code>
                {relHint !== null && (
                  <span className="pb-rel-hint" data-testid="pb-rel-hint">
                    in project
                  </span>
                )}
              </>
            ) : (
              <span className="muted small">
                {mode === "dir" ? "Select a folder" : "Click a file to select (double-click folder to enter)"}
              </span>
            )}
          </div>
          <div className="dlg-actions">
            <button data-testid="pb-cancel" onClick={onClose}>
              Cancel
            </button>
            <button
              className="primary"
              data-testid="pb-confirm"
              disabled={!candidatePath || loading}
              onClick={() => confirm()}
            >
              {btnLabel}
            </button>
          </div>
        </div>
        <div className="muted small">
          Browsing the machine running SoC Builder (local disk or remote server over SSH). Double-click a folder to enter; Enter to confirm, Esc to close.
        </div>
      </div>
    </div>
  );
}
