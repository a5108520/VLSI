import { useCallback, useDeferredValue, useEffect, useMemo, useState } from "react";
import { api } from "../api";
import { PATTERN_HELP } from "../pattern";
import { filterTreeInfo, rowToTree, worstSeverity, type TreeNode } from "../model";
import type { HierarchyRow } from "../types";

interface Props {
  selectedPath: string | null;
  issuesByPath: Record<string, Record<string, number>>;
  onSelect: (path: string, childCount: number) => void;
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

export function HierarchyTree({ selectedPath, issuesByPath, onSelect }: Props) {
  const [root, setRoot] = useState<TreeNode | null>(null);
  const [open, setOpen] = useState<Set<string>>(new Set());
  const [query, setQuery] = useState("");
  const [fullyLoaded, setFullyLoaded] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [loaded, setLoaded] = useState(false);

  useEffect(() => {
    api.hierarchy(undefined, 1).then((rows) => {
      const t = treeFromRows(rows);
      setRoot(t);
      setLoaded(true);
      if (t) setOpen(new Set([t.path]));
    }).catch((e) => setErr(e.message));
  }, []);

  const loadChildren = useCallback(async (path: string) => {
    const rows = await api.hierarchy(path, 1);
    const kids = rows.filter((r) => r.depth === 1).map(rowToTree);
    setRoot((r) => (r ? replace(r, path, kids) : r));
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

  // Searching needs the whole hierarchy once (lazy browsing otherwise).
  useEffect(() => {
    if (!query || fullyLoaded) return;
    api.hierarchy(undefined, 64).then((rows) => {
      const t = treeFromRows(rows);
      if (t) { setRoot(t); setFullyLoaded(true); }
    }).catch((e) => setErr(e.message));
  }, [query, fullyLoaded]);

  const q = useDeferredValue(query);   // typing stays responsive on a 125k-instance tree
  const found = useMemo(() => (root ? filterTreeInfo(root, q) : null), [root, q]);
  const shown = found?.tree ?? null;

  const row = (n: TreeNode, depth: number): React.ReactNode => {
    const isOpen = query ? true : open.has(n.path);
    const sev = worstSeverity(issuesByPath[n.path]);
    return (
      <div key={n.path}>
        <div className={`tree-row ${selectedPath === n.path ? "sel" : ""}`} style={{ paddingLeft: 8 + depth * 14 }}
             data-testid={`tree-node-${n.path}`}
             onClick={() => onSelect(n.path, n.childCount)}>
          <span className="tree-toggle" data-testid={`tree-toggle-${n.path}`}
                onClick={(e) => { e.stopPropagation(); if (n.childCount > 0) void toggle(n); }}>
            {n.childCount > 0 ? (isOpen ? "▾" : "▸") : "·"}
          </span>
          <span className="tree-name">{n.name}</span>
          <span className="tree-def">{n.definition}</span>
          {sev && <span className={`dot ${sev}`} title={`worst issue: ${sev}`} />}
        </div>
        {isOpen && n.children?.map((c) => row(c, depth + 1))}
      </div>
    );
  };

  return (
    <div className="panel tree" data-testid="hierarchy">
      <input className="search" placeholder="search instances / definitions (glob, re:)" title={PATTERN_HELP} value={query}
             data-testid="tree-search" onChange={(e) => setQuery(e.target.value)} />
      <div className="tree-body">
        {err && <div className="err">{err}</div>}
        {q && found?.truncated && <div className="muted small tree-note" data-testid="tree-truncated">first {found.matches} matches shown: type more to narrow it</div>}
        {shown ? row(shown, 0) : <div className="empty" data-testid="tree-empty">{query ? "no match" : loaded
          ? "No design: the last build elaborated nothing (the compile failed). See the errors in Problems / the compile log." : "loading..."}</div>}
      </div>
    </div>
  );
}
