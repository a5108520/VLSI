import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api";
import { PATTERN_HELP } from "../pattern";
import { parentPath, rowToTree, worstSeverity, type TreeNode } from "../model";
import type { HierarchyRow } from "../types";
import { ContextMenu, type MenuEntry, type MenuState } from "./SchematicEdit";

interface Props {
  selectedPath: string | null;
  issuesByPath: Record<string, Record<string, number>>;
  onSelect: (path: string, childCount: number) => void;
  onOpenRtl?: (path: string) => void;
  onPortMap?: (path: string) => void;
  onConnectivity?: (path: string) => void;
  onLogicDetail?: (path: string) => void;
}

/** Build a full tree from flat depth-first rows. */
function treeFromRows(rows: HierarchyRow[]): TreeNode | null {
  if (!rows.length) return null;
  const root = rowToTree(rows[0]);
  const stack: { depth: number; node: TreeNode }[] = [{ depth: rows[0].depth, node: root }];
  root.children = [];
  for (const r of rows.slice(1)) {
    while (stack.length && stack[stack.length - 1].depth >= r.depth) stack.pop();
    const n = rowToTree(r);
    n.children = [];
    stack[stack.length - 1].node.children!.push(n);
    stack.push({ depth: r.depth, node: n });
  }
  // A node that has children in the design but none in these rows is an unloaded boundary
  // (lazy browsing): mark it `null`, otherwise it would look loaded-and-empty and never fetch.
  const mark = (n: TreeNode) => {
    if (n.children && n.children.length === 0 && n.childCount > 0) n.children = null;
    n.children?.forEach(mark);
  };
  mark(root);
  return root;
}

function replace(node: TreeNode, path: string, children: TreeNode[]): TreeNode {
  if (node.path === path) return { ...node, children };
  if (!node.children) return node;
  return { ...node, children: node.children.map((c) => replace(c, path, children)) };
}

function findNode(node: TreeNode | null, path: string): TreeNode | null {
  if (!node) return null;
  if (node.path === path) return node;
  if (!node.children) return null;
  for (const c of node.children) {
    if (path === c.path || path.startsWith(c.path + ".")) {
      const hit = findNode(c, path);
      if (hit) return hit;
    }
  }
  return null;
}

function ancestorPaths(rootPath: string, targetPath: string): string[] {
  if (!targetPath || targetPath === rootPath || !targetPath.startsWith(rootPath + ".")) return [];
  const rest = targetPath.slice(rootPath.length + 1).split(".");
  const out: string[] = [rootPath];
  let cur = rootPath;
  for (let i = 0; i < rest.length - 1; i++) {
    cur = `${cur}.${rest[i]}`;
    out.push(cur);
  }
  return out;
}

export function HierarchyTree({ selectedPath, issuesByPath, onSelect, onOpenRtl, onPortMap, onConnectivity, onLogicDetail }: Props) {
  const [root, setRoot] = useState<TreeNode | null>(null);
  const [open, setOpen] = useState<Set<string>>(new Set());
  const [query, setQuery] = useState("");
  const [searchRes, setSearchRes] = useState<{ tree: TreeNode | null; matches: number; truncated: boolean } | null>(null);
  const [searching, setSearching] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [loaded, setLoaded] = useState(false);
  const [focusedPath, setFocusedPath] = useState<string | null>(null);
  const [menu, setMenu] = useState<MenuState | null>(null);
  const searchSeq = useRef(0);
  const rootRef = useRef<TreeNode | null>(null);
  rootRef.current = root;
  const rowRefs = useRef(new Map<string, HTMLDivElement>());

  useEffect(() => {
    api.hierarchy(undefined, 1).then((rows) => {
      const t = treeFromRows(rows);
      setRoot(t);
      setLoaded(true);
      if (t) setOpen(new Set([t.path]));
    }).catch((e) => setErr(e.message));
  }, []);

  const loadChildren = useCallback(async (path: string): Promise<TreeNode[]> => {
    const rows = await api.hierarchy(path, 1);
    const kids = rows.filter((r) => r.depth === 1).map(rowToTree);
    setRoot((r) => {
      const next = r ? replace(r, path, kids) : r;
      rootRef.current = next;
      return next;
    });
    return kids;
  }, []);

  const toggle = useCallback(async (n: TreeNode) => {
    const next = new Set(open);
    if (next.has(n.path)) next.delete(n.path);
    else {
      next.add(n.path);
      if (n.children === null) await loadChildren(n.path);
    }
    setOpen(next);
  }, [open, loadChildren]);

  // Auto-reveal ancestors and scroll into view whenever selectedPath changes
  useEffect(() => {
    if (!selectedPath || !rootRef.current || query.trim()) return;
    let cancel = false;
    setFocusedPath(selectedPath);
    const ancestors = ancestorPaths(rootRef.current.path, selectedPath);
    (async () => {
      let cur = rootRef.current;
      for (const anc of ancestors) {
        if (cancel || !cur) return;
        const node = findNode(cur, anc);
        if (node && node.childCount > 0 && node.children === null) {
          try {
            const kids = await loadChildren(anc);
            if (cancel) return;
            cur = cur ? replace(cur, anc, kids) : cur;
          } catch {
            break;
          }
        }
      }
      if (cancel) return;
      if (ancestors.length) {
        setOpen((prev) => {
          let changed = false;
          const next = new Set(prev);
          for (const a of ancestors) if (!next.has(a)) { next.add(a); changed = true; }
          return changed ? next : prev;
        });
      }
      setPending(selectedPath);
    })();
    return () => { cancel = true; };
  }, [selectedPath, loaded, query, loadChildren]);

  // Server-side hierarchy search: never downloads the whole 100k+ instance tree.
  useEffect(() => {
    const q = query.trim();
    if (!q) {
      searchSeq.current++;
      setSearchRes(null);
      setSearching(false);
      setErr(null);
      return;
    }
    const n = ++searchSeq.current;
    setSearching(true);
    const t = setTimeout(() => {
      api.hierarchySearch(q).then((r) => {
        if (n !== searchSeq.current) return;
        setErr(null);
        setSearchRes({ tree: treeFromRows(r.rows), matches: r.matches, truncated: r.truncated });
      }).catch((e) => {
        if (n !== searchSeq.current) return;
        setSearchRes({ tree: null, matches: 0, truncated: false });
        setErr(e.message);
      }).finally(() => {
        if (n === searchSeq.current) setSearching(false);
      });
    }, 120);
    return () => clearTimeout(t);
  }, [query]);

  const q = query.trim();
  const shown = q ? (searchRes?.tree ?? null) : root;

  const depths = useRef(new Map<string, number>());
  const visibleNodes = useMemo(() => {
    const out: TreeNode[] = [];
    const walk = (n: TreeNode, depth = 0) => {
      out.push(n);
      depths.current.set(n.path, depth);
      const isOpen = q ? true : open.has(n.path);
      if (isOpen && n.children) n.children.forEach((c) => walk(c, depth + 1));
    };
    if (shown) walk(shown);
    return out;
  }, [shown, q, open]);

  // a long list draws only the rows in view (all rows have one height)
  const body = useRef<HTMLDivElement>(null);
  const [view, setView] = useState({ top: 0, height: 600 });
  const [rowHeight, setRowHeight] = useState(22);
  const virtual = visibleNodes.length > 150;
  useEffect(() => {
    const el = body.current;
    const [a, b] = Array.from(el?.querySelectorAll<HTMLElement>(".tree-row") ?? []).slice(-2);   // the top row is taller
    const pitch = a && b ? b.getBoundingClientRect().top - a.getBoundingClientRect().top : 0;   // with any space between rows
    if (pitch > 0 && Math.abs(pitch - rowHeight) > 0.01) setRowHeight(pitch);
    if (el && el.clientHeight && el.clientHeight !== view.height) setView((v) => ({ ...v, height: el.clientHeight }));
  });
  const reveal = useCallback((path: string) => {
    const drawn = rowRefs.current.get(path);
    if (drawn) { drawn.scrollIntoView({ block: "nearest" }); return true; }
    const i = visibleNodes.findIndex((x) => x.path === path);
    const el = body.current;
    if (i < 0 || !el) return false;
    el.scrollTop = Math.max(0, i * rowHeight - el.clientHeight / 2);
    return true;
  }, [visibleNodes, rowHeight]);
  const [pending, setPending] = useState<string | null>(null);   // to scroll to once its row is listed
  useEffect(() => { if (pending && reveal(pending)) setPending(null); }, [pending, reveal]);
  const start = virtual ? Math.max(0, Math.min(visibleNodes.length - 1, Math.floor(view.top / rowHeight) - 20)) : 0;
  const end = virtual ? Math.min(visibleNodes.length, start + Math.ceil(view.height / rowHeight) + 40) : visibleNodes.length;

  const collapseAll = () => {
    setOpen(root ? new Set([root.path]) : new Set());
  };

  const openMenuFor = (n: TreeNode, x: number, y: number) => {
    const isOpen = open.has(n.path);
    const items: MenuEntry[] = [
      { id: "tree-select", label: "Show in Schematic", run: () => onSelect(n.path, n.childCount) },
      ...(onOpenRtl ? [{ id: "tree-rtl", label: "Open RTL", run: () => onOpenRtl(n.path) }] : []),
      ...(onPortMap ? [{ id: "tree-ports", label: "Port map", run: () => onPortMap(n.path) }] : []),
      ...(onConnectivity ? [{ id: "tree-conn", label: "Connectivity trace", run: () => onConnectivity(n.path) }] : []),
      ...(onLogicDetail ? [{ id: "tree-logic", label: "Logic Detail", run: () => onLogicDetail(n.path) }] : []),
      "-",
      ...(n.childCount > 0 && !q ? [{ id: "tree-toggle", label: isOpen ? "Collapse" : "Expand", run: () => { void toggle(n); } }] : []),
      { id: "tree-copy-path", label: "Copy hierarchical path", run: () => { void navigator.clipboard?.writeText(n.path); } },
      { id: "tree-copy-def", label: `Copy module (${n.definition})`, run: () => { void navigator.clipboard?.writeText(n.definition); } },
    ];
    setMenu({ x, y, title: `${n.name} (${n.definition})`, items });
  };

  const onKeyDown = (e: React.KeyboardEvent) => {
    if (!visibleNodes.length) return;
    const curPath = focusedPath ?? selectedPath ?? visibleNodes[0].path;
    const idx = Math.max(0, visibleNodes.findIndex((x) => x.path === curPath));
    const cur = visibleNodes[idx];
    if (e.key === "ArrowDown") {
      e.preventDefault();
      const next = visibleNodes[Math.min(visibleNodes.length - 1, idx + 1)];
      setFocusedPath(next.path);
      reveal(next.path);
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      const prev = visibleNodes[Math.max(0, idx - 1)];
      setFocusedPath(prev.path);
      reveal(prev.path);
    } else if (e.key === "ArrowRight") {
      e.preventDefault();
      if (cur.childCount > 0) {
        if (!q && !open.has(cur.path)) void toggle(cur);
        else if (cur.children && cur.children.length > 0) {
          const child = cur.children[0];
          setFocusedPath(child.path);
          reveal(child.path);
        }
      }
    } else if (e.key === "ArrowLeft") {
      e.preventDefault();
      if (!q && cur.childCount > 0 && open.has(cur.path)) void toggle(cur);
      else {
        const par = parentPath(cur.path);
        if (par && visibleNodes.some((x) => x.path === par)) {
          setFocusedPath(par);
          reveal(par);
        }
      }
    } else if (e.key === "Enter") {
      e.preventDefault();
      onSelect(cur.path, cur.childCount);
    }
  };

  const row = (n: TreeNode, depth: number): React.ReactNode => {
    const isOpen = q ? true : open.has(n.path);
    const sev = worstSeverity(issuesByPath[n.path]);
    const isSel = selectedPath === n.path;
    const isFocused = focusedPath === n.path && !isSel;
    return (
        <div
          key={n.path}
          ref={(el) => { if (el) rowRefs.current.set(n.path, el); else rowRefs.current.delete(n.path); }}
          className={`tree-row ${isSel ? "sel" : ""}`}
          style={{ paddingLeft: 8 + depth * 14, ...(isFocused ? { outline: "1px solid var(--focus, #4d8dff)", outlineOffset: -1 } : undefined) }}
          data-testid={`tree-node-${n.path}`}
          onClick={() => { setFocusedPath(n.path); onSelect(n.path, n.childCount); }}
          onContextMenu={(e) => { e.preventDefault(); setFocusedPath(n.path); openMenuFor(n, e.clientX, e.clientY); }}
        >
          <span className="tree-toggle" data-testid={`tree-toggle-${n.path}`}
                onClick={(e) => { e.stopPropagation(); if (n.childCount > 0) void toggle(n); }}>
            {n.childCount > 0 ? (isOpen ? "▾" : "▸") : "·"}
          </span>
          <span className="tree-name">{n.name}</span>
          <span className="tree-def">{n.definition}</span>
          {sev && <span className={`dot ${sev}`} title={`worst issue: ${sev}`} />}
        </div>
    );
  };

  return (
    <div className="panel tree" data-testid="hierarchy">
      <div className="tree-bar" style={{ display: "flex", alignItems: "center", gap: 4, padding: "6px 8px 4px" }}>
        <input className="search" style={{ margin: 0, flex: 1, width: "auto", minWidth: 0 }} placeholder="search instances / definitions (glob, re:)" title={PATTERN_HELP} value={query}
               data-testid="tree-search" onChange={(e) => setQuery(e.target.value)} />
        <button className="small" data-testid="tree-collapse-all" title="Collapse all to top level" disabled={!root || !!q}
                onClick={collapseAll}>⊟</button>
      </div>
      <div className="tree-body" tabIndex={0} onKeyDown={onKeyDown} ref={body}
           onScroll={(e) => { const el = e.currentTarget; setView({ top: el.scrollTop, height: el.clientHeight }); }}>
        {err && <div className="err">{err}</div>}
        {q && searchRes?.truncated && <div className="muted small tree-note" data-testid="tree-truncated">first {searchRes.matches} matches shown: type more to narrow it</div>}
        {shown ? <>
          {start > 0 && <div style={{ height: start * rowHeight }} />}
          {visibleNodes.slice(start, end).map((n) => row(n, depths.current.get(n.path) ?? 0))}
          {end < visibleNodes.length && <div style={{ height: (visibleNodes.length - end) * rowHeight }} />}
        </> : <div className="empty" data-testid="tree-empty">{q ? (searching ? "searching..." : "no match") : loaded
          ? "No design: the last build elaborated nothing (the compile failed). See the errors in Problems / the compile log." : "loading..."}</div>}
      </div>
      {menu && <ContextMenu menu={menu} onClose={() => setMenu(null)} />}
    </div>
  );
}
