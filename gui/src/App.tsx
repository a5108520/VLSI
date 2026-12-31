/* eslint-disable @typescript-eslint/no-explicit-any */
import { PATTERN_HELP } from "./pattern";
import { Suspense, lazy, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { type SnapRow, api, localTime, setViewSnapshot } from "./api";
import { Connections, Trace } from "./components/BottomPanel";
import { CommandPalette, InstanceConnectivityView, OverviewView, PathFinderView, PortMapView, ProblemsView, SnapshotDiffView, type PaletteCommand } from "./components/Workbench";
import { ConnectPanel, queueBridge } from "./components/ConnectPanel";
import { HierarchyTree } from "./components/HierarchyTree";
import { DesignDialog, type DialogKind } from "./components/Dialogs";
import { ProjectDialog, reloadOnProject } from "./components/ProjectDialog";
import { Welcome } from "./components/Welcome";
import type { AppState } from "./api";
import { ExportWorkspace } from "./components/ExportWorkspace";
import { SpecPanel } from "./components/SpecPanel";
import { IoStudio } from "./components/IoStudio";
import { VirtualSystem } from "./components/VirtualSystem";
import { HelpViewer } from "./components/HelpViewer";
import { ChangeSetView, HistoryList, type Op } from "./components/ChangeSet";
import { RecipesPanel } from "./components/Recipes";
import { ChangeReports, EquivBox } from "./components/ReviewReport";
import { RemoteBanner, RemoteDialog } from "./components/RemoteDialog";
import { Icon } from "./components/Icons";
import { IP_DRAG, IpPanel, type IpDrop } from "./components/IpPanel";
import { ConnectivityPanel, InterfacesPanel, OutlinePanel, OutputPanel, SetsPanel, SnapshotsPanel } from "./components/Panels";
import { SearchDialog } from "./components/SearchDialog";
import { Properties, type TraceOpts } from "./components/Properties";
import { ExplorerPanel } from "./components/Explorer";
import { resetCompletions } from "./editorIntel";
import { LogicView } from "./components/LogicView";
import { Schematic } from "./components/Schematic";
import { ContextMenu, EditPanel, SelectionBar, edgeMenu, fanOutSpec, findPin, groupSpec, moveIntoSpec, moveOutSpec, multiPinMenu, nodeMenu,
         paneMenu, pinMenu, ungroupSpec, type Ctx, type EditSpec, type MenuState, buildMenu, toolActions } from "./components/SchematicEdit";
import { breadcrumbs, findingsFor, mergeTrace, parentPath, scopeFor, totalIssues } from "./model";
import type { DrawnWire, Finding, SchEdge, SchGraph, Selection, SourceRef, Summary, TraceResult } from "./types";
import logoUrl from "./assets/logo.svg";

const SourceView = lazy(() => import("./components/SourceView"));   // Monaco is loaded when the first RTL tab opens

/* Workbench shell (VS Code style): menu + toolbar, activity bar, left dock (Explorer / Hierarchy / IP / Interfaces / Sets /
   Snapshots), tabbed editor area with an optional split (Schematic, RTL files, Trace, Connection composer), bottom dock
   (Problems / Output / Connections), right inspector (Properties / Outline / Connectivity), status bar. */

type TabKind = "schematic" | "rtl" | "trace" | "connect" | "overview" | "ports" | "iconn" | "path" | "diff" | "changes" | "edit";
interface TabDef { id: string; kind: TabKind; title: string; source?: SourceRef; uid?: number; arg?: string }   // uid: stable React key (a tab that follows navigation changes its id)
type LeftPanel = "explorer" | "hierarchy" | "ip" | "interfaces" | "sets" | "snapshots" | "recipes";
type RightTab = "properties" | "outline" | "connectivity";
type BottomTab = "problems" | "output" | "connections";

const SCHEMATIC: TabDef = { id: "schematic", kind: "schematic", title: "Schematic" };
/* Activity bar, top to bottom in the order of the work: overview | navigate (hierarchy, files, search) | what the design
   holds (interfaces, IP, saved selections) | history (changes & snapshots, compare, recipes). Export sits at the bottom.
   "-" = a separator. A panel entry toggles the left dock; an action opens a tab / dialog. */
type ActItem = "-" | { panel?: LeftPanel; action?: "overview" | "diff" | "search"; icon: string; title: string; tid: string };
const ACTIVITY: ActItem[] = [
  { action: "overview", icon: "a-overview", title: "Design overview: modules, instance counts, issues", tid: "act-overview" }, "-",
  { panel: "hierarchy", icon: "a-hierarchy", title: "Hierarchy: the elaborated instance tree", tid: "act-hierarchy" },
  { panel: "explorer", icon: "a-files", title: "Explorer: the compiled source files", tid: "act-explorer" },
  { action: "search", icon: "a-search", title: "Pattern search & bulk selection (find ports, flip-flops, resets... and export)", tid: "act-search" }, "-",
  { panel: "interfaces", icon: "a-interfaces", title: "Interfaces: logical buses (AXI, APB...) and their links", tid: "act-interfaces" },
  { panel: "ip", icon: "a-ip", title: "IP catalog: add / replace / upgrade IP blocks", tid: "tab-ip" },
  { panel: "sets", icon: "a-sets", title: "Selection sets: saved selections for export and edits", tid: "act-sets" }, "-",
  { panel: "snapshots", icon: "a-snapshots", title: "Changes & snapshots: undo applied changes, browse / clean up snapshots", tid: "act-snapshots" },
  { action: "diff", icon: "a-diff", title: "Compare snapshots: what changed between two builds", tid: "act-diff" },
  { panel: "recipes", icon: "a-recipes", title: "Recipes: saved changes to replay on a new design delivery", tid: "act-recipes" },
];

function drag(onMove: (dx: number, dy: number) => void) {
  return (e: React.MouseEvent) => {
    e.preventDefault();
    const x0 = e.clientX, y0 = e.clientY;
    const move = (ev: MouseEvent) => onMove(ev.clientX - x0, ev.clientY - y0);
    const up = () => { window.removeEventListener("mousemove", move); window.removeEventListener("mouseup", up); };
    window.addEventListener("mousemove", move);
    window.addEventListener("mouseup", up);
  };
}

export default function App() {
  const [summary, setSummary] = useState<Summary | null>(null);
  const [findings, setFindings] = useState<Finding[]>([]);
  const [scope, setScope] = useState<string | null>(null);
  const [selection, setSelection] = useState<Selection>(null);
  const [expanded, setExpanded] = useState<string[]>([]);
  const [theme, setThemeState] = useState<"dark" | "light">(() => (localStorage.getItem("sb.theme") === "light" ? "light" : "dark"));
  useEffect(() => { document.documentElement.dataset.theme = theme; localStorage.setItem("sb.theme", theme); }, [theme]);

  // ---- workbench state
  const uidSeq = useRef(0);
  const [tabs, setTabs] = useState<TabDef[]>([SCHEMATIC]);
  const [dirtyTabs, setDirtyTabs] = useState<Record<string, boolean>>({});
  const [tabMenu, setTabMenu] = useState<{ x: number; y: number; tab: TabDef; group: 1 | 2 } | null>(null);
  const [tabOverflow, setTabOverflow] = useState<1 | 2 | null>(null);
  const [a1, setA1] = useState("schematic");                 // active tab of the primary group
  const [split, setSplit] = useState(false);
  const [splitPct, setSplitPct] = useState(50);
  const editorsRef = useRef<HTMLDivElement>(null);
  const [a2, setA2] = useState<string | null>(null);         // active tab of the secondary group
  const [leftPanel, setLeftPanel] = useState<LeftPanel>("hierarchy");
  const [leftOpen, setLeftOpen] = useState(true);
  const [rightTab, setRightTab] = useState<RightTab>("properties");
  const [rightOpen, setRightOpen] = useState(true);
  const [bottomTab, setBottomTab] = useState<BottomTab>("problems");
  const [bottomOpen, setBottomOpen] = useState(true);
  const [lw, setLw] = useState(285), [rw, setRw] = useState(330), [bh, setBh] = useState(240);
  const [log, setLog] = useState<string[]>([]);
  const logOut = useCallback((m: string) => setLog((l) => [...l.slice(-199), `[${new Date().toTimeString().slice(0, 8)}] ${m}`]), []);

  const [trace, setTrace] = useState<TraceResult | null>(null);
  const [traceParams, setTraceParams] = useState<TraceOpts>({});
  const [traceError, setTraceError] = useState<string | null>(null);
  const [schHelpOpen, setSchHelpOpen] = useState(false);
  const [scopeHist, setScopeHist] = useState<{ stack: string[]; idx: number }>({ stack: [], idx: -1 });
  const [edge, setEdge] = useState<SchEdge | null>(null);
  const [graph, setGraph] = useState<SchGraph | null>(null);
  const dossierSch = useRef<import("./components/Schematic").DossierSchematic | null>(null);
  const [fatal, setFatal] = useState<string | null>(null);
  const [connectPort, setConnectPort] = useState<string | null>(null);
  const [epoch, setEpoch] = useState(0);
  const [logicLevel, setLogicLevel] = useState<"abstract" | "functional" | "detailed">("abstract");   // Logic Detail (independent of Trace)
  const [detail, setDetail] = useState(false);          // pins view: every port, exact bits, drag to connect
  const [pinQ, setPinQ] = useState("");
  const [pinQLive, setPinQLive] = useState("");
  const [unconnectedOnly, setUnconnectedOnly] = useState(false);
  const [selectedPin, setSelectedPin] = useState<string | null>(null);
  const [drawn, setDrawn] = useState<DrawnWire | null>(null);
  const [exportOpen, setExportOpen] = useState(false);
  const [specOpen, setSpecOpen] = useState(false);
  const [specFor, setSpecFor] = useState<string | null>(null);   // the instance Spec Studio was opened from
  const openSpec = useCallback((p: string | null) => { setSpecFor(p); setSpecOpen(true); }, []);
  const [ioOpen, setIoOpen] = useState<string | null | false>(false);
  const [ioRecipe, setIoRecipe] = useState<string | undefined>(undefined);
  const [vsysOpen, setVsysOpen] = useState(false);
  const [ipDrop, setIpDrop] = useState<IpDrop | null>(null);   // an IP catalog row dropped onto the schematic
  const [ipOver, setIpOver] = useState(false);
  const [vsysHidden, setVsysHidden] = useState(false);      // behind IO Studio opened from it: kept as it is
  const [helpDoc, setHelpDoc] = useState<string | null>(null);      // a shipped guide (Help menu)   // false = closed, else the instance it opened for
  const [searchOpen, setSearchOpen] = useState(false);
  const [searchInit, setSearchInit] = useState<{ query?: string; source: string } | null>(null);
  // "Bulk connect from here…": Pattern Search with only the source preset; the query and the selection stay the user's
  const openBulkFrom = useCallback((source: string) => { setSearchInit({ source }); setSearchOpen(true); }, []);
  const [snaps, setSnaps] = useState<SnapRow[]>([]);
  const [autoSnap, setAutoSnap] = useState(false);
  useEffect(() => { api.snapshotSettings().then((s) => setAutoSnap(s.auto)).catch(() => undefined); }, []);
  const toggleAutoSnap = (on: boolean) => { setAutoSnap(on); return api.setAutoSnapshot(on).then((s) => {
    setAutoSnap(s.auto);
    logOut(s.auto ? "Auto snapshot on: every applied change keeps its snapshot." : "Auto snapshot off: only Build & Check keeps a snapshot; an applied change replaces the working snapshot.");
  }).catch((e) => { setAutoSnap(!on); setToast(e.message); }); };
  const [viewSnap, setViewSnap] = useState<string | null>(null);   // null = latest
  const [stale, setStale] = useState<string[]>([]);               // IDE sync: files edited outside the GUI
  // ---- schematic editing
  const [editSpec, setEditSpec] = useState<EditSpec | null>(null);
  const [menu, setMenu] = useState<MenuState | null>(null);
  const [selPins, setSelPins] = useState<string[]>([]);
  const [selNodes, setSelNodes] = useState<string[]>([]);
  const [scopeDef, setScopeDef] = useState("");
  const [toast, setToast] = useState<string | null>(null);
  useEffect(() => { if (!toast) return; const t = setTimeout(() => setToast(null), 6000); return () => clearTimeout(t); }, [toast]);

  useEffect(() => {
    const t = setTimeout(() => setPinQLive(pinQ), 250);
    return () => clearTimeout(t);
  }, [pinQ]);

  useEffect(() => { api.snapshots().then(setSnaps).catch(() => undefined); }, []);
  // desktop app (`socbuilder app`): File > Open project / New project; plain `serve` has no /api/app endpoints
  const [appState, setAppState] = useState<AppState | null | undefined>(undefined);   // undefined = not known yet
  // ?open=<project.yaml> (a launcher / link): open it through the Open Project dialog, also when a project is open
  const [launch, setLaunch] = useState(() => {
    const q = new URLSearchParams(window.location.search);
    const p = q.get("open");
    return p ? { project: p, rebuild: q.get("rebuild") === "1" } : undefined;
  });
  const [projectDlg, setProjectDlg] = useState<"open" | "new" | "empty" | null>(launch ? "open" : null);
  const [remoteDlg, setRemoteDlg] = useState(false);
  useEffect(() => { api.appState().then(setAppState).catch(() => setAppState(null)); }, []);
  useEffect(() => {
    Promise.all([api.summary(), api.findings()]).then(([s, f]) => {
      setSummary(s); setFindings(f); setScope(s.top); setScopeHist({ stack: [s.top], idx: 0 });
      logOut(`Loaded ${s.project}: top ${s.top}, snapshot ${s.snapshot_id}, ${s.compile_pass ? "compile PASS" : "compile FAIL"}.`);
      // what project.yaml pulls in (waiver files, IP catalogs, listed recipes) is loaded now, not at first use
      api.projectInputs().then((pi) => {
        const parts = [
          pi.waivers ? `${pi.waivers.count} waiver(s) from ${pi.waivers.files.length} file(s)` + (pi.waivers.stale || pi.waivers.expired ? ` (${pi.waivers.stale} stale, ${pi.waivers.expired} expired)` : "") : null,
          pi.catalog ? `${pi.catalog.ips} IP(s) in ${pi.catalog.roots.length} catalog(s)` : null,
          pi.recipes ? `${pi.recipes.length} listed recipe(s)` : null,
        ].filter(Boolean);
        if (parts.length) logOut(`Project inputs: ${parts.join("; ")}.`);
        for (const p of pi.problems) logOut(`Project input problem (${p.kind}${p.where ? " " + p.where : ""}): ${p.message}`);
        if (pi.problems.length) setToast(`${pi.problems.length} problem(s) in the waivers / IP catalog / recipes of project.yaml - see the Output log`);
      }).catch(() => undefined);
    }).catch((e) => setFatal(e.message));
  }, [logOut]);

  // waived findings (waivers.yaml) were reviewed: only the Problems list shows them (on request); badges and counts do not
  const activeFindings = useMemo(() => findings.filter((f) => !f.waived), [findings]);
  const issuesByPath = useMemo(() => {
    const out: Record<string, Record<string, number>> = {};
    for (const f of activeFindings) {
      let p: string | null = f.instance_path;
      while (p) {
        (out[p] ??= {})[f.severity] = (out[p][f.severity] ?? 0) + 1;
        p = parentPath(p);
      }
    }
    return out;
  }, [activeFindings]);

  const selectedInstance = selection?.type === "instance" ? selection.path : null;

  // ---- tabs
  const openTab = useCallback((t: TabDef) => {
    setTabs((cur) => {
      const i = cur.findIndex((x) => x.id === t.id);
      if (i < 0) return [...cur, { ...t, uid: ++uidSeq.current }];
      return cur.map((x) => (x.id === t.id ? { ...x, ...t } : x));
    });
    setA1(t.id);
  }, []);
  const closeTab = useCallback((id: string) => {
    if (id === "schematic") return;
    if (dirtyTabs[id] && !window.confirm("This file has unsaved changes. Close anyway?")) return;
    if (id === "trace") setTrace(null);
    setDirtyTabs((m) => { if (!m[id]) return m; const n = { ...m }; delete n[id]; return n; });
    setTabs((cur) => {
      const next = cur.filter((x) => x.id !== id);
      const nonSch = next.filter((x) => x.kind !== "schematic");
      setA1((a) => (a === id ? "schematic" : a));
      setA2((a) => {
        if (a !== id) return nonSch.length ? a : null;
        const fallback = nonSch[nonSch.length - 1]?.id ?? null;
        if (!fallback) setSplit(false);
        return fallback;
      });
      if (!nonSch.length) setSplit(false);
      return next;
    });
  }, [dirtyTabs]);
  const closeOtherTabs = useCallback((keepId: string) => {
    const victims = tabs.filter((x) => x.kind !== "schematic" && x.id !== keepId);
    if (!victims.length) return;
    const dirtyCount = victims.filter((x) => dirtyTabs[x.id]).length;
    if (dirtyCount > 0 && !window.confirm(`Close ${victims.length} other tab(s) (${dirtyCount} with unsaved changes)?`)) return;
    const victimIds = new Set(victims.map((x) => x.id));
    if (victimIds.has("trace")) setTrace(null);
    setDirtyTabs((m) => {
      const n = { ...m };
      victimIds.forEach((id) => delete n[id]);
      return n;
    });
    setTabs((cur) => {
      const next = cur.filter((x) => !victimIds.has(x.id));
      const nonSch = next.filter((x) => x.kind !== "schematic");
      setA1((a) => (victimIds.has(a) ? keepId : a));
      setA2((a) => {
        if (!nonSch.length) { setSplit(false); return null; }
        if (a && !victimIds.has(a)) return a;
        const fallback = nonSch[nonSch.length - 1]?.id ?? null;
        if (!fallback) setSplit(false);
        return fallback;
      });
      return next;
    });
  }, [tabs, dirtyTabs]);
  const moveTabToSplit = useCallback((tab: TabDef, fromGroup: 1 | 2) => {
    if (tab.kind === "schematic") return;
    if (fromGroup === 1) {
      setSplit(true);
      setA2(tab.id);
      setA1((cur) => (cur === tab.id ? "schematic" : cur));
    } else {
      setA1(tab.id);
    }
  }, []);
  useEffect(() => {
    if (!tabMenu && tabOverflow === null) return;
    const off = () => { setTabMenu(null); setTabOverflow(null); };
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") off(); };
    window.addEventListener("click", off);
    window.addEventListener("keydown", onKey);
    return () => { window.removeEventListener("click", off); window.removeEventListener("keydown", onKey); };
  }, [tabMenu, tabOverflow]);
  const openTrace = useCallback(() => openTab({ id: "trace", kind: "trace", title: "Trace" }), [openTab]);
  const openComposer = useCallback(() => openTab({ id: "connect", kind: "connect", title: "Connection composer" }), [openTab]);
  const openOverview = useCallback(() => openTab({ id: "overview", kind: "overview", title: "Design overview" }), [openTab]);
  const openPortMap = useCallback((p: string) => openTab({ id: `ports:${p}`, kind: "ports", title: `Ports: ${p.split(".").pop()}`, arg: p }), [openTab]);
  const openInstConnectivity = useCallback((p: string) => openTab({ id: `iconn:${p}`, kind: "iconn", title: `Connectivity: ${p.split(".").pop()}`, arg: p }), [openTab]);
  const openPathFinder = useCallback((from?: string) => openTab({ id: "path", kind: "path", title: "Path finder", arg: from ?? "" }), [openTab]);
  const openDiff = useCallback(() => openTab({ id: "diff", kind: "diff", title: "Compare snapshots" }), [openTab]);
  const [queue, setQueue] = useState<Op[]>([]);
  const [prefill, setPrefill] = useState<{ module?: string; instance?: string }>({});
  const openChangeSet = useCallback((module?: string, instance?: string) => {
    if (module || instance) setPrefill({ module, instance });
    openTab({ id: "changes", kind: "changes", title: "Change set" });
  }, [openTab]);
  const [palette, setPalette] = useState<null | "quick" | "command">(null);
  // any panel's previewed plan can be kept in the Change set ("Add to Change set") and applied together with others
  useEffect(() => {
    queueBridge.add = (ops) => { setQueue((q) => [...q, ...ops as Op[]]); openChangeSet(); setToast(`${ops.length} operation(s) added to the Change set`); };
    return () => { queueBridge.add = undefined; };
  }, [openChangeSet]);
  const [problemFilter, setProblemFilter] = useState<string | undefined>(undefined);
  const [problemSev, setProblemSev] = useState<{ sev: string; n: number } | undefined>(undefined);   // Overview tile: only this severity
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const k = e.key.toLowerCase();
      if ((e.ctrlKey || e.metaKey) && e.shiftKey && k === "p") { e.preventDefault(); setPalette("command"); }
      else if ((e.ctrlKey || e.metaKey) && !e.shiftKey && k === "p") { e.preventDefault(); setPalette("quick"); }
      else if ((e.ctrlKey || e.metaKey) && e.altKey && k === "b") { e.preventDefault(); setRightOpen((v) => !v); }
      else if ((e.ctrlKey || e.metaKey) && !e.shiftKey && k === "b") { e.preventDefault(); setLeftOpen((v) => !v); }
      else if ((e.ctrlKey || e.metaKey) && k === "j") { e.preventDefault(); setBottomOpen((v) => !v); }
      else if ((e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey && k === "w") {
        if (a1 !== "schematic") { e.preventDefault(); closeTab(a1); }
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [a1, closeTab]);
  const openRtl = useCallback((s: SourceRef) => openTab({ id: `rtl:${s.rel_path}`, kind: "rtl", title: s.rel_path.split("/").pop() ?? s.rel_path, source: s }), [openTab]);
  const navigateRtl = useCallback((fromId: string, s: SourceRef) => {
    // go to definition / back inside an RTL tab: the tab follows the file (a tab already showing it is used instead)
    setTabs((cur) => {
      const same = cur.find((x) => x.id === `rtl:${s.rel_path}`);
      if (same && same.id !== fromId) return cur.map((x) => (x.id === same.id ? { ...x, source: s } : x));
      return cur.map((x) => (x.id === fromId ? { ...x, id: `rtl:${s.rel_path}`, title: s.rel_path.split("/").pop() ?? s.rel_path, source: s } : x));
    });
    setA1((a) => (a === fromId ? `rtl:${s.rel_path}` : a));
    setA2((a) => (a === fromId ? `rtl:${s.rel_path}` : a));
  }, []);
  const lastRtl = [...tabs].reverse().find((t) => t.kind === "rtl");
  const showRtlPanel = useCallback(() => {
    if (lastRtl) setA1(lastRtl.id); else { setLeftOpen(true); setLeftPanel("explorer"); }
  }, [lastRtl]);

  const setScopeTo = useCallback((s: string, push = true) => {
    setScope(s); setEdge(null); setExpanded([]);
    if (push) {
      setScopeHist((h) => {
        if (h.stack[h.idx] === s) return h;
        const head = h.stack.slice(0, h.idx + 1);
        const next = [...head, s].slice(-64);
        return { stack: next, idx: next.length - 1 };
      });
    }
  }, []);

  const canScopeBack = scopeHist.idx > 0;
  const canScopeFwd = scopeHist.idx >= 0 && scopeHist.idx < scopeHist.stack.length - 1;
  const scopeBack = useCallback(() => {
    setScopeHist((h) => {
      if (h.idx <= 0) return h;
      const ni = h.idx - 1;
      const target = h.stack[ni];
      setScope(target); setEdge(null); setExpanded([]);
      return { ...h, idx: ni };
    });
  }, []);
  const scopeForward = useCallback(() => {
    setScopeHist((h) => {
      if (h.idx < 0 || h.idx >= h.stack.length - 1) return h;
      const ni = h.idx + 1;
      const target = h.stack[ni];
      setScope(target); setEdge(null); setExpanded([]);
      return { ...h, idx: ni };
    });
  }, []);

  const openLogicDetail = useCallback((path: string) => {
    setSelection({ type: "instance", path });
    setScopeTo(path);
    setLogicLevel("functional");
    setA1("schematic");
  }, [setScopeTo]);

  const onTreeSelect = useCallback((path: string, childCount: number) => {
    setSelection({ type: "instance", path });
    setScopeTo(scopeFor(path, childCount));
    setLogicLevel("abstract");
    setA1("schematic");
  }, [setScopeTo]);

  const onDrill = useCallback((path: string) => {
    setSelection({ type: "instance", path });
    setScopeTo(path);
    setA1("schematic");
  }, [setScopeTo]);

  const onToggle = useCallback((id: string) => {
    setExpanded((e) => (e.includes(id) ? e.filter((x) => x !== id) : [...e, id]));
  }, []);

  const onSelectEdge = useCallback((e: SchEdge) => {
    setEdge(e); setSelection({ type: "edge", edge: e }); setBottomTab("connections"); setBottomOpen(true);
  }, []);

  const onConnect = useCallback((port: string) => { setConnectPort(port); setDrawn(null); openComposer(); }, [openComposer]);
  useEffect(() => { setSelPins([]); setSelNodes([]); setMenu(null); }, [scope, epoch]);
  useEffect(() => { if (scope) api.instance(scope).then((d) => setScopeDef(d.definition)).catch(() => setScopeDef("")); }, [scope, epoch]);
  const runEdit = useCallback((s: EditSpec) => { setEditSpec(s); openTab({ id: "edit", kind: "edit", title: "Edit" }); }, [openTab]);

  useEffect(() => {   // files changed outside the GUI: the next poll only after the last one answered (never piled up)
    let stop = false, timer = 0;
    const poll = () => api.stale().then((r) => { if (!stop) setStale(r.changed.map((c) => c.rel_path)); }).catch(() => undefined)
      .finally(() => { if (!stop) timer = window.setTimeout(poll, 4000); });
    poll();
    return () => { stop = true; window.clearTimeout(timer); };
  }, [epoch]);

  const latestId = snaps.length ? snaps[snaps.length - 1].snapshot_id : null;
  // snapshots are named by date / time; Build & Check makes checkpoints, an apply an auto snapshot (auto snapshot on) or the one working snapshot
  const [showAllSnaps, setShowAllSnaps] = useState(false);
  const snapLabel = (iso: string) => localTime(iso);
  const viewingOld = viewSnap !== null && viewSnap !== latestId;
  const switchSnapshot = useCallback((id: string) => {
    const latest = snaps.length ? snaps[snaps.length - 1].snapshot_id : null;
    const target = id === latest ? null : id;
    setViewSnapshot(target ?? undefined);
    setViewSnap(target);
    Promise.all([api.summary(), api.findings()]).then(([s, f]) => {
      setSummary(s); setFindings(f); setTrace(null); setEdge(null); setExpanded([]);
      setTabs((cur) => cur.filter((x) => x.kind !== "rtl")); setA1("schematic"); setA2(null); setEpoch((n) => n + 1);
      logOut(`Viewing snapshot ${s.snapshot_id}${target ? " (read-only)" : " (latest)"}.`);
    }).catch((e) => setFatal(e.message));
  }, [snaps, logOut]);

  // after an applied change set the design was recompiled: reload everything that is derived from it
  const onApplied = useCallback((keepRedo = false) => {
    if (!keepRedo) setRedoStack([]);
    setViewSnapshot(undefined); setViewSnap(null);
    api.snapshots().then(setSnaps).catch(() => undefined);
    Promise.all([api.summary(), api.findings()]).then(([s, f]) => {
      setSummary(s); setFindings(f); setTrace(null); setEdge(null); setExpanded([]); setEpoch((n) => n + 1);
      logOut(`Design recompiled: snapshot ${s.snapshot_id}, ${f.length} finding(s).`);
    }).catch((e) => setFatal(e.message));
  }, [logOut]);

  // a waiver was added: findings, counts and schematic colours change, the snapshot does not
  const reloadFindings = useCallback(() => {
    Promise.all([api.summary(), api.findings()]).then(([s, f]) => {
      setSummary(s); setFindings(f); setEpoch((n) => n + 1);
      logOut(`Waivers updated: ${f.filter((x) => !x.waived).length} active finding(s), ${f.filter((x) => x.waived).length} waived.`);
    }).catch((e) => setToast(e.message));
  }, [logOut]);

  const onSelectEndpoint = useCallback((path: string) => setSelection({ type: "endpoint", path }), []);
  const onSelectPin = useCallback((path: string) => { setSelectedPin(path); setSelection({ type: "endpoint", path }); }, []);
  const onDraw = useCallback((w: DrawnWire) => {
    // a wire dropped on (or dragged from) one pin of a multi-selection = fan out to the whole selection
    if (selPins.length >= 2 && (selPins.includes(w.to) || selPins.includes(w.from))) {
      const srcPath = selPins.includes(w.to) ? w.from : w.to;
      const src = findPin(graph, srcPath);
      const targets = selPins.filter((p) => p !== srcPath).map((p) => findPin(graph, p)).filter((x): x is NonNullable<typeof x> => !!x);
      const s = src ? fanOutSpec(scope ?? "", scopeDef, src, targets) : "the source pin is not in this view";
      if (typeof s === "string") setToast(s); else runEdit(s);
      return;
    }
    setDrawn(w); setConnectPort(null); openComposer();
  }, [openComposer, selPins, graph, scope, scopeDef, runEdit]);

  const onTrace = useCallback((endpoint: string, direction: string, collapse: boolean, resolved: boolean, opts?: TraceOpts) => {
    setTraceError(null);
    const depth = opts?.depth ?? 10;
    const nextParams: TraceOpts = { bits: opts?.bits, stop_at_ff: opts?.stop_at_ff, ignore_clk_rst: opts?.ignore_clk_rst, depth };
    setTraceParams(nextParams);
    api.trace(endpoint, direction, collapse, resolved, depth, 500, nextParams)
      .then((t) => { setTrace(t); openTrace(); logOut(`Trace ${direction} of ${endpoint}: ${t.nodes.length} nodes, ${t.edges.length} edges.`); })
      .catch((e) => { setTrace(null); setTraceError(e.message); openTrace(); logOut(`Trace failed: ${e.message}`); });
  }, [openTrace, logOut]);

  // trace on from a pin of the trace schematic (Verdi-like): added to the trace on screen, same mode
  const [traceBusy, setTraceBusy] = useState<string | null>(null);
  const traceActions = useMemo(() => ({
    expand: (pin: string, direction: "loads" | "drivers", full: boolean) => {
      if (!trace) return;
      setTraceBusy(pin);
      api.trace(pin, direction, trace.mode === "collapsed", trace.mode === "resolved", full ? 64 : 10, full ? 2000 : 500, traceParams)
        .then((t) => {
          setTrace((cur) => (cur ? mergeTrace(cur, t, pin, direction) : t));
          logOut(`Trace ${direction} of ${pin}${full ? " to the end" : ""}: +${t.nodes.length - 1} pins${t.truncated ? " (stopped at the limit: + marks where)" : ""}.`);
        })
        .catch((e) => logOut(`Trace failed: ${e.message}`))
        .finally(() => setTraceBusy(null));
    },
    fresh: (pin: string, direction: "loads" | "drivers") => {
      if (trace) onTrace(pin, direction, trace.mode === "collapsed", trace.mode === "resolved", traceParams);
    },
  }), [trace, traceParams, onTrace, logOut]);

  // RTL opened while the schematic is showing goes BESIDE it (second editor group): both stay visible
  const openRtlBeside = useCallback((s: SourceRef) => {
    const id = `rtl:${s.rel_path}`;
    setTabs((cur) => cur.some((x) => x.id === id) ? cur.map((x) => (x.id === id ? { ...x, source: s } : x))
      : [...cur, { id, kind: "rtl", title: s.rel_path.split("/").pop() ?? s.rel_path, source: s, uid: ++uidSeq.current }]);
    setSplit(true); setA2(id);
  }, []);
  const onOpenSource = useCallback((object: string) => {
    api.source(object).then((s) => (a1 === "schematic" ? openRtlBeside(s) : openRtl(s))).catch(() => logOut(`No source for ${object}.`));
  }, [openRtl, openRtlBeside, logOut, a1]);

  const openLogicRtl = useCallback((file: string, line: number) => openRtlBeside({ object: "", rel_path: file, start_line: line, start_col: 1, end_line: line, end_col: 1, origin: "direct", text: "", stale: false }), [openRtlBeside]);
  const onOpenFile = useCallback((rel: string) => {
    const s: SourceRef = { object: "", rel_path: rel, start_line: 1, start_col: 1, end_line: 1, end_col: 1, origin: "direct", text: "", stale: false };
    if (split) openRtlBeside(s); else openRtl(s);
  }, [openRtl, openRtlBeside, split]);

  // a finding: show WHERE it is - the schematic goes to the instance (its parent scope, node selected and zoomed,
  // the pin selected) and stays visible; the RTL opens beside it in the second editor group
  const [focus, setFocus] = useState<{ path: string; n: number } | null>(null);
  const onOpenFinding = useCallback((f: Finding) => {
    const inst = f.instance_path ?? (f.endpoint_path ? parentPath(f.endpoint_path) : null);
    if (inst) {
      const top = summary?.top ?? inst;
      setScopeTo(inst === top || !parentPath(inst) ? inst : (parentPath(inst) as string));
      setFocus({ path: inst, n: Date.now() });
    }
    if (f.endpoint_path) { setSelectedPin(f.endpoint_path); setSelection({ type: "endpoint", path: f.endpoint_path }); }
    else if (inst) setSelection({ type: "instance", path: inst });
    setLogicLevel("abstract");
    setA1("schematic");
    api.source(f.id).then(openRtlBeside).catch(() => logOut(`No source location for ${f.check_id} (${f.instance_path ?? f.endpoint_path ?? f.id}).`));
  }, [summary, setScopeTo, logOut, openRtlBeside]);

  // from the RTL editor (right-click): show the elaborated object in the schematic; the RTL moves BESIDE it (group 2)
  const showInSchematic = useCallback((path: string, kind: string) => {
    const inst = kind === "instance" || kind === "module" ? path : (parentPath(path) ?? path);
    const top = summary?.top ?? inst;
    setScopeTo(inst === top || !parentPath(inst) ? inst : (parentPath(inst) as string));
    setFocus({ path: inst, n: Date.now() });
    if (kind === "port" || kind === "signal") { setSelectedPin(path); setSelection({ type: "endpoint", path }); }
    else setSelection({ type: "instance", path: inst });
    if (a1.startsWith("rtl:")) { setSplit(true); setA2(a1); }
    setLogicLevel("abstract");
    setA1("schematic");
  }, [summary, setScopeTo, a1]);
  const inspect = useCallback((path: string, kind: string) => {
    setSelection(kind === "port" || kind === "signal" ? { type: "endpoint", path } : { type: "instance", path });
    setRightTab("properties"); setRightOpen(true);
  }, []);
  useEffect(() => { resetCompletions(); }, [epoch, viewSnap]);

  // the issue badges of a schematic node / the inspector: list that instance's findings and go to the first one
  const onIssues = useCallback((path: string) => {
    setProblemFilter(path); setBottomTab("problems"); setBottomOpen(true);
    const mine = activeFindings.filter((f) => f.instance_path === path || (f.instance_path ?? f.endpoint_path ?? "").startsWith(path + "."));
    const rank = (f: Finding) => (f.severity === "fatal" || f.severity === "error" ? 0 : f.severity === "warning" ? 1 : 2);
    const first = [...mine].sort((a, b) => rank(a) - rank(b))[0];
    if (first) onOpenFinding(first);
  }, [activeFindings, onOpenFinding]);

  const [redoStack, setRedoStack] = useState<{ plan_id: string; refs: string; reason: string; override_reason?: string }[]>([]);
  const redoTop = redoStack.length ? redoStack[redoStack.length - 1] : null;
  const redoLast = useCallback(() => {
    if (!redoTop) return;
    if (!window.confirm(`Redo the undone change (${redoTop.plan_id})? It is applied again exactly as planned; it is refused if the files changed since.`)) return;
    api.apply(redoTop.plan_id, redoTop.override_reason, { refs: redoTop.refs, reason: redoTop.reason }).then(() => api.recompile())
      .then(() => { setRedoStack((s) => s.slice(0, -1)); setToast(`Redone: ${redoTop.plan_id}`); onApplied(true); }).catch((e) => setToast(e.message));
  }, [redoTop, onApplied]);
  const undoLast = useCallback(() => {
    api.history().then((h) => {
      const last = h.find((x: any) => x.state === "applied");
      if (!last) { setToast("Nothing to undo: no change applied through the GUI."); return; }
      if (!window.confirm(`Undo the last applied change (${last.plan_id}, ${last.files.length} file(s))?`)) return;
      api.revert(last.plan_id).then(() => api.recompile()).then(() => {
        setRedoStack((s) => [...s, {
          plan_id: last.plan_id,
          refs: (last.trace?.refs ?? []).join(" "),
          reason: last.trace?.reason ?? "",
          override_reason: last.override_reason || last.override || undefined,
        }]);
        setToast(`Undone: ${last.plan_id} (Redo puts it back)`);
        onApplied(true);
      }).catch((e) => setToast(e.message));
    }).catch((e) => setToast(e.message));
  }, [onApplied]);
  const [openMenu, setOpenMenu] = useState<string | null>(null);
  const [dialog, setDialog] = useState<{ kind: DialogKind; instance: string | null } | null>(null);
  const [building, setBuilding] = useState(false);
  const [equivOpen, setEquivOpen] = useState(false);
  const [reviewOpen, setReviewOpen] = useState(false);
  const build = useCallback(() => {
    setBuilding(true);
    logOut("Build & Check started…");
    api.recompile(true).then(() => onApplied()).catch((e) => { setFatal(e.message); logOut(`Build failed: ${e.message}`); }).finally(() => setBuilding(false));
  }, [onApplied, logOut]);
  const openDesign = useCallback((kind: DialogKind, instance?: string) => setDialog({ kind, instance: instance ?? selectedInstance }), [selectedInstance]);
  const editCtx: Ctx = {
    scope: scope ?? "", scopeDef, scopeParent: scope ? parentPath(scope) : null, graph, selPins, selNodes, detail, readOnly: viewingOld, run: runEdit, fail: (m) => setToast(m),
    onConnect, onTrace: (ep, dir) => onTrace(ep, dir, true, false), onOpenSource,
    onSelectPinList: setSelPins, onSelectNodes: setSelNodes, onDrill,
    onProps: (s) => { setSelection(s); setRightTab("properties"); setRightOpen(true); }, onPortMap: openPortMap, onConnectivity: openInstConnectivity, onLogicDetail: openLogicDetail, onIoStudio: (p: string) => setIoOpen(p), onSpecStudio: openSpec,
    onDesign: (k, i) => openDesign(k, i), onSearch: (query, source) => { setSearchInit({ query: query ?? undefined, source }); setSearchOpen(true); },
    onUp: () => { if (scope) setScopeTo(parentPath(scope) ?? scope); }, onAddIp: () => { setLeftPanel("ip"); setLeftOpen(true); },
    onToggleView: () => setDetail((d) => !d),
    instDef: (p) => api.instance(p).then((d) => ({ definition: d.definition, ports: d.port_groups.flatMap((g) => g.ports).map((x) => ({ name: x.name, connected: x.connected, direction: x.direction })) })),
  };
  const ctxRef = useRef(editCtx); ctxRef.current = editCtx;
  const onContext = useCallback((t: Parameters<NonNullable<React.ComponentProps<typeof Schematic>["onContext"]>>[0], x: number, y: number) => {
    const c = ctxRef.current;
    if (t.kind === "pin") {
      const multi = c.selPins.length > 1 && c.selPins.includes(t.path);
      setMenu({ x, y, title: multi ? `${c.selPins.length} pins` : t.path.split(".").slice(-2).join("."), items: pinMenu(c, t.path) });
    } else if (t.kind === "node") {
      setMenu({ x, y, title: `${t.node.label} (${t.node.definition})`, items: nodeMenu(c, t.node) });
    } else if (t.kind === "edge") {
      setMenu({ x, y, title: `wire ${t.edge.label}`, items: edgeMenu(c, t.edge) });
    } else setMenu({ x, y, title: c.scopeDef || c.scope, items: paneMenu(c) });
  }, []);
  const onPinClick = useCallback((path: string, add: boolean) => {
    setSelPins((cur) => (add ? (cur.includes(path) ? cur.filter((x) => x !== path) : [...cur, path]) : [path]));
    setSelectedPin(path); setSelection({ type: "endpoint", path });
  }, []);
  // regroup by drag & drop: an instance (or the whole selection it belongs to) onto a sibling = move into it,
  // onto the parent's breadcrumb = move out one level
  const dragged = (id: string) => {
    const c = ctxRef.current;
    const ids = c.selNodes.includes(id) && c.selNodes.length > 1 ? c.selNodes : [id];
    return ids.map((x) => c.graph?.nodes.find((n) => n.id === x)).filter((n): n is NonNullable<typeof n> => !!n && n.kind === "instance");
  };
  const onDropOnNode = useCallback((src: string, target: string) => {
    const c = ctxRef.current;
    const t = c.graph?.nodes.find((n) => n.id === target);
    if (viewingOld || !t) return;
    const s = moveIntoSpec(c, dragged(src), t);
    if (typeof s === "string") setToast(s); else runEdit(s);
  }, [viewingOld, runEdit]);  // eslint-disable-line react-hooks/exhaustive-deps
  const onDropOnCrumb = useCallback((src: string, crumb: string) => {
    const c = ctxRef.current;
    if (viewingOld || crumb === c.scope) return;
    if (crumb !== c.scopeParent) { setToast(`Drop on ${c.scopeParent ?? "the parent"}: instances move out one level at a time.`); return; }
    const s = moveOutSpec(c, dragged(src));
    if (typeof s === "string") setToast(s); else runEdit(s);
  }, [viewingOld, runEdit]);  // eslint-disable-line react-hooks/exhaustive-deps
  const onNodeSelect = useCallback((id: string, add: boolean) => {
    setSelNodes((cur) => (add ? (cur.includes(id) ? cur.filter((x) => x !== id) : [...cur, id]) : [id]));
  }, []);
  // keyboard on the schematic: Del = disconnect, Esc = clear selection/trace, Ctrl+Z = undo, Ctrl+Y/Ctrl+Shift+Z = redo, Alt+Arrows = scope nav
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement | null;
      if (el && (el.closest("input, textarea, select, [contenteditable=true], .monaco-editor"))) return;
      const c = ctxRef.current;
      if (e.key === "Escape") { setSelPins([]); setSelNodes([]); setMenu(null); setSchHelpOpen(false); setTrace(null); return; }
      if (e.altKey && !e.ctrlKey && !e.metaKey && !e.shiftKey) {
        if (e.key === "ArrowLeft") { e.preventDefault(); scopeBack(); return; }
        if (e.key === "ArrowRight") { e.preventDefault(); scopeForward(); return; }
        if (e.key === "ArrowUp") { e.preventDefault(); if (c.scope) setScopeTo(parentPath(c.scope) ?? c.scope); return; }
      }
      if ((e.ctrlKey || e.metaKey) && !e.shiftKey && e.key.toLowerCase() === "z") { e.preventDefault(); if (!viewingOld) undoLast(); return; }
      if ((e.ctrlKey || e.metaKey) && ((e.shiftKey && e.key.toLowerCase() === "z") || (!e.shiftKey && e.key.toLowerCase() === "y"))) {
        e.preventDefault(); if (!viewingOld) redoLast(); return;
      }
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "g" && !viewingOld && a1 === "schematic") {
        e.preventDefault();
        const ids = c.selNodes.length ? c.selNodes : selection?.type === "instance" ? [selection.path] : [];
        const ns = ids.map((x) => c.graph?.nodes.find((n) => n.id === x || n.members.includes(x))).filter((n): n is NonNullable<typeof n> => !!n && n.kind === "instance");
        if (!ns.length) { setToast("Select instances first (Ctrl+click)."); return; }
        const s = e.shiftKey ? ungroupSpec(c, ns[0]) : groupSpec(c, ns);
        if (typeof s === "string") setToast(s); else runEdit(s);
        return;
      }
      if (e.key === "Delete" && !viewingOld) {
        if (c.selPins.length > 1) { const it = multiPinMenu(c)[0]; if (it !== "-" && !it.disabled) { e.preventDefault(); it.run?.(); } return; }
        if (c.selPins.length === 1) { const it = pinMenu(c, c.selPins[0]).find((x) => x !== "-" && x.id === "pin-disconnect"); if (it && it !== "-" && !it.disabled) { e.preventDefault(); it.run?.(); } return; }
        if (selection?.type === "edge") { const it = edgeMenu(c, selection.edge)[0]; if (it !== "-" && !it.disabled) { e.preventDefault(); it.run?.(); } return; }
        if (selection?.type === "instance" && selection.path !== summary?.top && a1 === "schematic") { e.preventDefault(); openDesign("remove", selection.path); }
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [viewingOld, undoLast, redoLast, scopeBack, scopeForward, setScopeTo, selection, summary, a1, openDesign, runEdit]);
  const toggleSplit = useCallback(() => {
    setSplit((s) => {
      if (!s) setA2((cur) => cur ?? tabs.find((t) => t.kind !== "schematic" && t.id !== a1)?.id ?? null);
      return !s;
    });
  }, [tabs, a1]);
  const showLeft = (p: LeftPanel) => { if (leftOpen && leftPanel === p) setLeftOpen(false); else { setLeftPanel(p); setLeftOpen(true); } };
  const showProblems = () => { setBottomTab("problems"); setBottomOpen(true); };
  const filterProblems = (t: string) => { setProblemFilter(t); setProblemSev({ sev: "all", n: Date.now() }); setBottomTab("problems"); setBottomOpen(true); };
  const problemsOfSeverity = (s: string) => { setProblemFilter(""); setProblemSev({ sev: s, n: Date.now() }); setBottomTab("problems"); setBottomOpen(true); };
  const RO = viewingOld ? "read-only: viewing an older snapshot" : undefined;
  const menus: { name: string; items: ("-" | { id: string; label: string; run?: () => void; disabled?: string })[] }[] = [
    { name: "File", items: [
      ...(appState ? [
        { id: "menu-open-project", label: "Open Project…", run: () => setProjectDlg("open") },
        { id: "menu-new-empty", label: "New Empty Project…", run: () => setProjectDlg("empty") },
      { id: "menu-new-project", label: "New Project from Filelist…", run: () => setProjectDlg("new") },
        ...appState.recent.filter((r) => r.project !== appState.current).slice(0, 5).map((r, i) => ({
          id: `menu-recent-${i}`, label: `Recent: ${r.name}`,
          run: () => { api.appOpen(r.project).then(() => window.location.reload()).catch((e) => setToast(e.message)); } })),
        "-" as const] : []),
      { id: "menu-connect", label: "Connect to Server…", run: () => setRemoteDlg(true) }, "-",
      { id: "menu-spec", label: "Spec Studio...", run: () => openSpec(null) },
      { id: "menu-export", label: "Export Design…", run: () => setExportOpen(true) },
      { id: "menu-filelist", label: "Generate Filelist…", run: () => setExportOpen(true) }, "-",
      { id: "menu-edit-rtl", label: "Edit RTL (open the RTL editor)…", run: showRtlPanel }] },
    { name: "View", items: [
      { id: "menu-theme", label: theme === "dark" ? "Theme: switch to Light" : "Theme: switch to Dark", run: () => setThemeState(theme === "dark" ? "light" : "dark") },
      { id: "menu-split", label: split ? "✓ Split editor" : "Split editor", run: toggleSplit },
      { id: "menu-left", label: leftOpen ? "✓ Left dock" : "Left dock", run: () => setLeftOpen(!leftOpen) },
      { id: "menu-right", label: rightOpen ? "✓ Inspector" : "Inspector", run: () => setRightOpen(!rightOpen) },
      { id: "menu-bottom", label: bottomOpen ? "✓ Bottom dock" : "Bottom dock", run: () => setBottomOpen(!bottomOpen) }, "-",
      { id: "menu-grouped", label: "Grouped schematic", run: () => setDetail(false) },
      { id: "menu-pins", label: "Pins schematic", run: () => setDetail(true) }, "-",
      { id: "menu-v-issues", label: "Problems", run: showProblems },
      { id: "menu-v-trace", label: "Trace tab", run: openTrace },
      { id: "menu-v-source", label: "RTL source", run: showRtlPanel }, "-",
      { id: "menu-v-overview", label: "Design overview", run: openOverview },
      { id: "menu-v-diff", label: "Compare snapshots…", run: openDiff }] },
    { name: "Go", items: [
      { id: "menu-g-top", label: "Go to top", run: () => { if (summary) setScopeTo(summary.top); } },
      { id: "menu-g-parent", label: "Up one level", run: () => { if (scope) setScopeTo(parentPath(scope) ?? scope); } },
      { id: "menu-g-sel", label: "Go to selected instance", run: () => { if (selectedInstance) setScopeTo(selectedInstance); } }, "-",
      { id: "menu-g-quick", label: "Quick open…  (Ctrl+P)", run: () => setPalette("quick") },
      { id: "menu-g-cmd", label: "Command palette…  (Ctrl+Shift+P)", run: () => setPalette("command") },
      { id: "menu-g-ports", label: "Port map of the selected instance", disabled: selectedInstance ? undefined : "select an instance first",
        run: () => { if (selectedInstance) openPortMap(selectedInstance); } }] },
    { name: "Design", items: [
      { id: "menu-d-addip", label: "Add IP…", disabled: RO, run: () => showLeft("ip") },
      { id: "menu-d-connect", label: "Connect…", disabled: RO, run: openComposer },
      { id: "menu-d-changeset", label: "Change set (ports, signals, connections, parameters)…", disabled: RO, run: () => openChangeSet() },
      { id: "menu-d-io", label: "IO Studio (.io of the selected instance's module)…", disabled: selectedInstance ? undefined : "select an instance first",
        run: () => setIoOpen(selectedInstance ?? null) },
      { id: "menu-d-vsys", label: "Virtual Design Studio (several instances in a virtual hierarchy → .io)…", run: () => setVsysOpen(true) }, "-",
      { id: "menu-d-replace", label: "Replace IP / Compare Versions…", disabled: RO, run: () => openDesign("replace") },
      { id: "menu-d-remove", label: "Remove IP / Dependency Review…", disabled: RO, run: () => openDesign("remove") },
      { id: "menu-d-param", label: "Change Parameter…", disabled: RO, run: () => openDesign("param") },
      { id: "menu-d-iface", label: "Interface Compatibility…", run: () => openDesign("iface") }, "-",
      { id: "menu-d-restructure", label: "Restructure / Extract Hierarchy…", disabled: RO, run: () => openDesign("extract") },
      { id: "menu-d-pattern", label: "Pattern Search & Bulk Selection…", run: () => setSearchOpen(true) }] },
    { name: "Trace", items: [
      { id: "menu-t-drivers", label: "Trace drivers of selection", disabled: selection?.type === "endpoint" ? undefined : "select a port or net first",
        run: () => { if (selection?.type === "endpoint") onTrace(selection.path, "drivers", true, false); } },
      { id: "menu-t-loads", label: "Trace loads of selection", disabled: selection?.type === "endpoint" ? undefined : "select a port or net first",
        run: () => { if (selection?.type === "endpoint") onTrace(selection.path, "loads", true, false); } }, "-",
      { id: "menu-t-path", label: "Find connection path…", run: () => openPathFinder(selection?.type === "endpoint" ? selection.path : "") }] },
    { name: "Build", items: [{ id: "menu-b-build", label: "Build & Check", run: build }, { id: "menu-b-equiv", label: "Equivalence check…", run: () => setEquivOpen(true) }] },
    { name: "Tools", items: [{ id: "menu-tl-ip", label: "IP Catalog", run: () => { setLeftPanel("ip"); setLeftOpen(true); } }] },
    { name: "Help", items: [
      { id: "menu-h-index", label: "What's where (every menu and panel)", run: () => setHelpDoc("gui-index") },
      { id: "menu-h-start", label: "Getting started", run: () => setHelpDoc("gui-start") },
      { id: "menu-h-explore", label: "Exploring the design", run: () => setHelpDoc("gui-explore") },
      { id: "menu-h-checks", label: "Findings, checks and waivers", run: () => setHelpDoc("gui-checks") },
      { id: "menu-h-trace", label: "Tracing connections", run: () => setHelpDoc("gui-trace") },
      { id: "menu-h-edit", label: "Editing the design", run: () => setHelpDoc("gui-edit") },
      { id: "menu-h-history", label: "Snapshots, history and comparing", run: () => setHelpDoc("gui-history") },
      { id: "menu-h-export", label: "Export and filelists", run: () => setHelpDoc("gui-export") },
      { id: "menu-h-recipes", label: "Recipes", run: () => setHelpDoc("gui-recipes") },
      { id: "menu-h-spec", label: "Spec Studio", run: () => setHelpDoc("gui-spec") },
      { id: "menu-h-remote", label: "Working on a remote Linux server", run: () => setHelpDoc("gui-remote") }, "-",
      { id: "menu-h-project", label: "project.yaml guide", run: () => setHelpDoc("project-yaml") }, "-",
      { id: "menu-h-io", label: "IO Studio guide", run: () => setHelpDoc("io-studio") },
      { id: "menu-h-io-rules", label: "IO Studio: writing rulesets (YAML)", run: () => setHelpDoc("io-rulesets") },
      { id: "menu-h-renesas-io", label: "Renesas IO rules (reference)", run: () => setHelpDoc("io-rules") }, "-",
      { id: "menu-h-about", label: "About SoC Builder", run: () => window.alert(`SoC Builder v${summary?.version}\nCompiler-backed SoC query, check and safe-edit platform.`) }] },
  ];

  if (appState?.app && !appState.current) return <Welcome state={appState} onOpenRecent={(project) => {
    api.appOpen(project)
      .then((r) => {
        if (!r.needs_blackbox && !r.needs_compat && !r.stale) reloadOnProject();
        else window.location.assign(`${window.location.pathname}?open=${encodeURIComponent(project)}`);
      })
      .catch(() => window.location.assign(`${window.location.pathname}?open=${encodeURIComponent(project)}`));
  }} />;   // desktop app with no project open
  if (fatal && appState === undefined) return <div className="fatal">Loading…</div>;
  if (fatal) return <div className="fatal" data-testid="fatal">Cannot load the design: {fatal}</div>;
  if (!summary || !scope) return <div className="fatal">Loading…</div>;

  const issues = totalIssues(summary.issues);
  const allFindings = findingsFor(activeFindings, null);
  const commands: PaletteCommand[] = [
    { id: "c-overview", label: "View: Design overview", run: openOverview },
    { id: "c-diff", label: "View: Compare snapshots", run: openDiff },
    { id: "c-path", label: "Trace: Find connection path", run: () => openPathFinder(selection?.type === "endpoint" ? selection.path : "") },
    { id: "c-ports", label: "Design: Port map of the selected instance", hint: selectedInstance ?? "select an instance first", disabled: !selectedInstance, run: () => { if (selectedInstance) openPortMap(selectedInstance); } },
    { id: "c-iconn", label: "Trace: Instance connectivity table (connected instances)", hint: selectedInstance ?? "select an instance first", disabled: !selectedInstance, run: () => { if (selectedInstance) openInstConnectivity(selectedInstance); } },
    { id: "c-changes", label: "Design: Change set", run: () => openChangeSet() },
    { id: "c-recipes", label: "Design: Recipes (replay saved changes)", run: () => { setLeftPanel("recipes"); setLeftOpen(true); } },
    { id: "c-history", label: "Design: Applied changes (undo)", run: () => { setLeftPanel("snapshots"); setLeftOpen(true); } },
    { id: "c-left", label: "View: Toggle left dock", hint: "Ctrl+B", run: () => setLeftOpen((v) => !v) },
    { id: "c-bottom", label: "View: Toggle bottom dock", hint: "Ctrl+J", run: () => setBottomOpen((v) => !v) },
    { id: "c-right", label: "View: Toggle inspector", hint: "Ctrl+Alt+B", run: () => setRightOpen((v) => !v) },
    { id: "c-explorer", label: "View: Explorer", run: () => { setLeftPanel("explorer"); setLeftOpen(true); } },
    { id: "c-hier", label: "View: Hierarchy", run: () => { setLeftPanel("hierarchy"); setLeftOpen(true); } },
    ...menus.flatMap((m) => m.items.filter((it): it is Exclude<typeof it, "-"> => it !== "-" && !!it.run)
      .map((it) => ({ id: it.id, label: `${m.name}: ${it.label.replace(/^✓ /, "").replace(/\s+\(Ctrl.*\)$/, "").replace(/…$/, "")}`, disabled: !!it.disabled, run: it.run! }))),
  ];

  const active1 = tabs.find((t) => t.id === a1) ?? SCHEMATIC;
  const active2 = split ? tabs.find((t) => t.id === a2 && t.kind !== "schematic") ?? null : null;
  const activeFile = active1.kind === "rtl" ? active1.source?.rel_path ?? null : null;

  const jumpToInstance = (p: string) => {
    setSelection({ type: "instance", path: p });
    setScopeTo(parentPath(p) ?? p);
    setFocus({ path: p, n: Date.now() });
    setLogicLevel("abstract");
    setA1("schematic");
  };

  const tabContent = (t: TabDef) => {
    if (t.kind === "rtl") return (
      <Suspense fallback={<div className="empty">loading editor…</div>}>
        <SourceView key={t.uid ?? t.id} source={t.source ?? null} onApplied={onApplied} readOnlyView={viewingOld}
                    theme={theme}
                    onDirtyChange={(dirty) => setDirtyTabs((m) => { if (!!m[t.id] === dirty) return m; const n = { ...m }; if (dirty) n[t.id] = true; else delete n[t.id]; return n; })}
                    onShowInLogic={openLogicDetail}
                    onNavigate={(s) => navigateRtl(t.id, s)}
                    actions={{ onTrace: (ep, dir) => onTrace(ep, dir, false, false), onShowInSchematic: showInSchematic, onShowInLogic: openLogicDetail, onInspect: inspect,
                               onConnect: viewingOld ? undefined : (p) => onConnect(p) }} />
      </Suspense>);
    if (t.kind === "trace") return <div className="tab-body"><Trace trace={trace} error={traceError} onSelectEndpoint={onSelectEndpoint} actions={traceActions} busy={traceBusy}
      onOpenInstance={jumpToInstance} onOpenSource={onOpenSource} onPathFrom={openPathFinder} traceParams={traceParams}
      onRerun={(p) => { if (trace) onTrace(trace.root, p.direction, p.collapse, p.resolved, { bits: p.bits, stop_at_ff: p.stop_at_ff, ignore_clk_rst: p.ignore_clk_rst, depth: p.depth }); }} /></div>;
    if (t.kind === "overview") return <div className="tab-body"><OverviewView summary={summary} findings={allFindings}
        onSelectInstance={jumpToInstance}
        onOpenFile={(rel, line) => openRtl({ object: "", rel_path: rel, start_line: line, start_col: 1, end_line: line, end_col: 1, origin: "direct", text: "", stale: false })}
        onFilterProblems={filterProblems} onShowSeverity={problemsOfSeverity} /></div>;
    if (t.kind === "ports") return <div className="tab-body"><PortMapView path={t.arg ?? ""} onSelectEndpoint={(p) => { onSelectEndpoint(p); setRightTab("properties"); setRightOpen(true); }}
        onTrace={onTrace} onOpenSource={onOpenSource} onEditConnections={viewingOld ? undefined : openInstConnectivity} /></div>;
    if (t.kind === "iconn") return <div className="tab-body"><InstanceConnectivityView key={`ic-${epoch}`} onEdit={viewingOld ? undefined : runEdit} path={t.arg ?? ""}
        onSelectEndpoint={(p) => { onSelectEndpoint(p); setRightTab("properties"); setRightOpen(true); }}
        onSelectInstance={jumpToInstance}
        onOpenConnectivity={openInstConnectivity} onTrace={onTrace} onOpenSource={onOpenSource} /></div>;
    if (t.kind === "path") return <div className="tab-body"><PathFinderView from={t.arg ?? ""} scope={scope} onSelectEndpoint={onSelectEndpoint}
        onOpenTrace={(r) => { setTrace(r); openTrace(); logOut(`Path ${r.root}: ${r.edges.length} hop(s) opened in Trace schematic.`); }}
        onShow={(r) => { setTrace(r); setLogicLevel("abstract"); setA1("schematic"); logOut(`Path ${r.root}: ${r.edges.length} hop(s) highlighted.`); }} /></div>;
    if (t.kind === "changes") return <div className="tab-body"><ChangeSetView queue={queue} setQueue={setQueue} prefill={prefill} onApplied={onApplied} readOnly={viewingOld} /></div>;
    if (t.kind === "diff") return <div className="tab-body"><SnapshotDiffView snaps={snaps} current={summary.snapshot_id}
        onSelectInstance={jumpToInstance}
        onSelectEndpoint={(p) => { onSelectEndpoint(p); setRightTab("properties"); setRightOpen(true); }} /></div>;
    if (t.kind === "connect") return <div className="tab-body"><ConnectPanel port={connectPort} drawn={drawn} onApplied={onApplied} readOnly={viewingOld} /></div>;
    if (t.kind === "edit") return <div className="tab-body">{editSpec ? <EditPanel spec={editSpec} onApplied={onApplied} readOnly={viewingOld}
        onQueue={(ops) => { setQueue((q) => [...q, ...ops]); openChangeSet(); setToast(`${ops.length} operation(s) added to the Change set`); }} />
      : <div className="empty">Right-click a pin, a wire, an instance or the canvas of the schematic.</div>}</div>;
    return null;
  };

  const tabStrip = (group: 1 | 2) => {
    const list = group === 1 ? tabs : tabs.filter((t) => t.kind !== "schematic");
    const cur = group === 1 ? a1 : a2;
    const showOverflow = list.length > 3;
    return (
      <div className="tabs ctabs" data-testid={group === 1 ? "center-tabs" : "center-tabs-2"}>
        <div className="etab-list">
          {list.map((t) => (
            <button key={t.id} className={`etab ${cur === t.id ? "on" : ""}`}
                    data-testid={t.kind === "schematic" ? "ctab-schematic" : t.kind === "rtl" ? (cur === t.id ? "tab-source" : undefined) : `tab-${t.kind}`}
                    title={`${t.source?.rel_path ?? t.title}${t.kind !== "schematic" ? " (middle-click to close · right-click for menu)" : " (right-click for menu)"}`}
                    onClick={() => (group === 1 ? setA1(t.id) : setA2(t.id))}
                    onMouseDown={(e) => { if (e.button === 1 && t.kind !== "schematic") e.preventDefault(); }}
                    onAuxClick={(e) => { if (e.button === 1 && t.kind !== "schematic") { e.preventDefault(); closeTab(t.id); } }}
                    onContextMenu={(e) => { e.preventDefault(); setTabOverflow(null); setTabMenu({ x: e.clientX, y: e.clientY, tab: t, group }); }}>
              <span className="eicon"><Icon size={14} name={{ schematic: "schematic", rtl: "code", trace: "trace", connect: "gear", overview: "dashboard", ports: "table", iconn: "route", path: "route", diff: "diff", changes: "layers", edit: "gear" }[t.kind]} /></span>{t.title}
              {dirtyTabs[t.id] && <span className="tab-dirty" data-testid={`dirty-${t.id}`} title="Unsaved changes">●</span>}
              {t.kind === "changes" && queue.length > 0 && <span className="tab-badge">{queue.length}</span>}
              {t.kind !== "schematic" && <span className="eclose" data-testid={`close-${t.id}`} onClick={(e) => { e.stopPropagation(); closeTab(t.id); }}>×</span>}
            </button>))}
        </div>
        <div className="etab-right">
          {showOverflow && (
            <span className="tab-overflow-wrap" onClick={(e) => e.stopPropagation()}>
              <button className={`etab-act tab-overflow-btn${tabOverflow === group ? " on" : ""}`}
                      data-testid={group === 1 ? "tab-overflow-btn" : "tab-overflow-btn-2"}
                      title={`All open tabs (${list.length})`}
                      onClick={() => { setTabMenu(null); setTabOverflow(tabOverflow === group ? null : group); }}>
                ▾ <span className="tab-ov-cnt">{list.length}</span>
              </button>
              {tabOverflow === group && (
                <div className="tab-overflow-menu" data-testid="tab-overflow-menu">
                  {list.map((t) => (
                    <div key={t.id} className={`tab-ov-row${cur === t.id ? " on" : ""}`} data-testid={`tab-ov-${t.id}`}
                         onClick={() => { if (group === 1) setA1(t.id); else setA2(t.id); setTabOverflow(null); }}>
                      <span className="tab-ov-name" title={t.source?.rel_path ?? t.title}>
                        {t.title}{dirtyTabs[t.id] ? " ●" : ""}
                      </span>
                      {t.kind !== "schematic" && (
                        <button className="tab-ov-x" title="Close tab" onClick={(e) => { e.stopPropagation(); closeTab(t.id); }}>×</button>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </span>
          )}
          {group === 1 && <button className="etab-act" data-testid="split-toggle" title="Split editor" onClick={toggleSplit}>{split ? "▣" : "◫"}</button>}
        </div>
      </div>
    );
  };

  return (
    <div id="app" className="ws">
      <header className="hdr2" data-testid="header">
        <div className="menubar">
          <b className="brand"><img className="brand-logo" src={logoUrl} alt="" width={18} height={18} />SoC Builder</b>
          <RemoteBanner />
          {menus.map((m) => (
            <span className="menu" key={m.name} data-testid={`menu-${m.name.toLowerCase()}`}>
              <button className={`menubtn ${openMenu === m.name ? "open" : ""}`} data-testid={`menu-${m.name.toLowerCase()}-btn`}
                      onClick={() => setOpenMenu(openMenu === m.name ? null : m.name)}
                      onMouseEnter={() => { if (openMenu) setOpenMenu(m.name); }}>{m.name}</button>
              {openMenu === m.name && (
                <div className="menudrop" data-testid={`menu-${m.name.toLowerCase()}-drop`} onMouseLeave={() => setOpenMenu(null)}>
                  {m.items.map((it, i) => it === "-" ? <hr key={i} /> : (
                    <button key={i} data-testid={it.id} disabled={!!it.disabled} title={it.disabled || undefined}
                            onClick={() => { setOpenMenu(null); it.run?.(); }}>{it.label}</button>))}
                </div>
              )}
            </span>
          ))}
          <button className="quickopen" data-testid="tb-quickopen" onClick={() => setPalette("quick")} title="Quick open (Ctrl+P) · commands (Ctrl+Shift+P)">
            <Icon name="search" size={13} /> <span>Search instances, files, commands</span><kbd>Ctrl+P</kbd></button>
          <span className={`snapchip ${stale.length && !viewSnap ? "stale" : ""}`} data-testid="snap-chip" title={`Snapshot ${summary.snapshot_id}`}>
            <span className="dot" /> {viewingOld ? "read-only snapshot" : stale.length && !viewSnap ? "files changed — rebuild" : "elaborated"}</span>
          <span className="grow" />
          <button className="tbtn" data-testid="tb-hist-back" disabled={!canScopeBack} onClick={scopeBack} title="Back in scope history (Alt+←)">←</button>
          <button className="tbtn" data-testid="tb-hist-fwd" disabled={!canScopeFwd} onClick={scopeForward} title="Forward in scope history (Alt+→)">→</button>
          <button className="tbtn" data-testid="tb-back" disabled={!scope || scope === summary.top} onClick={() => setScopeTo(parentPath(scope) ?? summary.top)} title="Up one level (Alt+↑)"><Icon name="back" size={15} /></button>
          <button className="tbtn run" data-testid="tb-build" disabled={building} onClick={build} title="Build &amp; Check"><Icon name="play" size={13} /> <span>Build &amp; Check</span></button>
          <button className="tbtn run equiv" data-testid="tb-equiv" disabled={building || viewingOld} onClick={() => setEquivOpen(true)}
                  title="Equivalence check: does each module whose RTL changed since a build still behave the same? (formal, per module; sub-instances as black boxes)">
            <Icon name="compare" size={13} /> <span>Equivalence</span></button>
          <span className="tb-info tb-top">Top <b data-testid="hdr-top">{summary.top}</b></span>
          <span className={`pill ${summary.compile_pass ? "pass" : "fail"}`} data-testid="hdr-compile"
                title={summary.compile_pass ? "Compile PASS: the RTL parsed and elaborated with no compiler errors. It says nothing about design checks: their findings (CONN, IF, ...) are the Issues / Problems." : "Compile FAIL: the compiler reported errors (Output tab); the model may be incomplete."}>Compile {summary.compile_pass ? "PASS" : "FAIL"}</span>
          <span className="tb-info tb-snap"><span className="tb-lbl">Snapshot</span>
            <select data-testid="tb-snapshot" data-count={snaps.length} value={viewSnap ?? latestId ?? summary.snapshot_id} onChange={(e) => (e.target.value === "__all" ? setShowAllSnaps((v) => !v) : switchSnapshot(e.target.value))}>
              {snaps.length === 0 && <option>{summary.snapshot_id}</option>}
              {snaps.map((sn, i) => ({ sn, i })).filter(({ sn, i }) => showAllSnaps || sn.kind !== "working" || i === snaps.length - 1 || sn.snapshot_id === viewSnap)
                .map(({ sn, i }) => <option key={sn.snapshot_id} value={sn.snapshot_id} title={sn.snapshot_id}>
                  {snapLabel(sn.checkpoint_at ?? sn.at ?? sn.created_at)}{sn.kind === "checkpoint" ? " ✓ checkpoint" : sn.kind === "auto" ? " · auto" : " · working"}{i === snaps.length - 1 ? " (latest)" : ""}</option>)}
              {snaps.some((sn, i) => sn.kind === "working" && i !== snaps.length - 1) && <option value="__all">{showAllSnaps ? "▴ kept snapshots only" : `▾ show all ${snaps.length} snapshots`}</option>}
            </select></span>
          <label className="tb-info tb-autosnap" data-testid="tb-autosnap-label"
                 title={"Auto snapshot. Off (default): only Build & Check keeps a snapshot; after an applied change the design is still recompiled, "
                   + "but that working snapshot is replaced by the next compile. On: every applied change keeps its snapshot (browse / compare it later; "
                   + "about one design-model copy each). Clean up old ones in the Snapshots panel."}>
            <input type="checkbox" data-testid="tb-autosnap" checked={autoSnap} onChange={(e) => toggleAutoSnap(e.target.checked)} /> Auto snapshot</label>
          <span className="muted tb-info tb-ver" title={summary.snapshot_id}>v{summary.version}</span>
          <span data-testid="hdr-project" className="tb-info tb-project">{summary.project}</span>
          <span className={`pill ${issues ? (summary.issues.error ? "fail" : "warn") : "pass"}`} data-testid="hdr-issues"
                onClick={showProblems} style={{ cursor: "pointer" }}>Issues: {issues}</span>
          <button className="tbtn" data-testid="tb-theme" title="Switch dark / light theme" onClick={() => setThemeState(theme === "dark" ? "light" : "dark")}><Icon name={theme === "dark" ? "sun" : "moon"} size={15} /></button>
        </div>
        {!viewingOld && summary.built_by_older && <div className="oldbanner" data-testid="older-tool-banner">
          This design was built by an older version of SoC Builder: findings may be outdated.
          <button className="small primary" style={{ marginLeft: 8 }} disabled={building} onClick={build}>Build &amp; Check now</button></div>}
        {viewingOld && <div className="oldbanner" data-testid="old-snapshot-banner">Viewing an older snapshot ({summary.snapshot_id}) — read-only. Edits are disabled; switch to the latest snapshot to change the design.
          <button onClick={() => latestId && switchSnapshot(latestId)}>Back to latest</button></div>}
        {!viewingOld && (summary.counts?.instances ?? 1) === 0 && <div className="oldbanner fail" data-testid="empty-design-banner">
          <b>No design to show:</b> the last build elaborated nothing - the compile failed with {summary.counts?.errors ?? summary.issues?.error ?? 0} compile error(s) (any compile error leaves the design empty).
          Fix them, or black-box modules that are not defined, then rebuild.
          <button className="small" data-testid="empty-show-errors" onClick={() => problemsOfSeverity("error")}>Show the errors</button>
          {appState?.app && <button className="small" data-testid="empty-open" onClick={() => { if (appState?.current) setLaunch({ project: appState.current, rebuild: false }); setProjectDlg("open"); }}
                  title="Lists the modules that are instantiated but not defined and offers to black-box them (project.yaml blackbox:), then rebuilds">Black-box undefined modules…</button>}
          <button className="small primary" disabled={building} onClick={build}>Build &amp; Check</button></div>}
        {stale.length > 0 && !viewSnap && <div className="oldbanner stale" data-testid="stale-banner">{stale.length} source file(s) changed outside the GUI ({stale.slice(0, 3).join(", ")}{stale.length > 3 ? ", …" : ""}). The design shown is the last build.
          <button data-testid="stale-build" onClick={build}>Build &amp; Check</button></div>}
      </header>

      {equivOpen && <div className="xmodal-bg" onClick={() => setEquivOpen(false)}>
        <div className="xmodal dlg wide" data-testid="dlg-equiv" role="dialog" onClick={(e) => e.stopPropagation()}>
          <div className="dlg-head"><h4>Equivalence check</h4><button data-testid="dlg-equiv-close" onClick={() => setEquivOpen(false)}>✕</button></div>
          <EquivBox bare initialScope={scope} />
        </div></div>}
      <div className="workbench" data-testid="workbench">
        {/* ------------------------------------------------------------ activity bar */}
        <aside className="activity" data-testid="activity-bar">
          {ACTIVITY.map((a, i) => a === "-" ? <span key={i} className="act-sep" /> : (
            <button key={a.tid} className={`act ${a.panel && leftOpen && leftPanel === a.panel ? "on" : ""}`} title={a.title} aria-label={a.title} data-testid={a.tid}
                    onClick={() => a.panel ? showLeft(a.panel) : a.action === "overview" ? openOverview() : a.action === "diff" ? openDiff() : setSearchOpen(true)}>
              <Icon name={a.icon} size={24} stroke={1.5} /></button>))}
          <span className="grow" />
          <button className="act" title="Export & filelist" data-testid="act-export" onClick={() => setExportOpen(true)}><Icon name="a-export" size={24} stroke={1.5} /></button>
        </aside>

        {/* ------------------------------------------------------------ left dock */}
        {leftOpen && (
          <>
            <aside className="dock ldock" style={{ width: lw }} data-testid="left-dock">
              <div className="dock-title">{{ explorer: "EXPLORER", hierarchy: "HIERARCHY", ip: "IP CATALOG", interfaces: "INTERFACES", sets: "SELECTION SETS", snapshots: "CHANGES & SNAPSHOTS", recipes: "RECIPES" }[leftPanel]}
                <button className="dock-x" title="Close" onClick={() => setLeftOpen(false)}>‹</button></div>
              <div className="dock-body">
                {leftPanel === "explorer" && <ExplorerPanel onOpenFile={onOpenFile} active={activeFile} runEdit={runEdit} onBuild={build} readOnly={viewingOld} />}
                {leftPanel === "hierarchy" && <HierarchyTree key={`tree-${epoch}`} selectedPath={selectedInstance} issuesByPath={issuesByPath} onSelect={onTreeSelect}
                  onOpenRtl={onOpenSource} onPortMap={openPortMap} onConnectivity={openInstConnectivity} onLogicDetail={openLogicDetail} />}
                {leftPanel === "ip" && <IpPanel scope={scope} onApplied={onApplied} drop={ipDrop} readOnly={viewingOld} />}
                {leftPanel === "interfaces" && <InterfacesPanel onSelect={(p) => { setSelection({ type: "endpoint", path: p }); setRightTab("connectivity"); setRightOpen(true); }}
                  onProblems={filterProblems} />}
                {leftPanel === "sets" && <SetsPanel onExport={() => setExportOpen(true)}
                  onOpenBulk={(item) => { setSearchInit({ query: item.query, source: "" }); setSearchOpen(true); }}
                  onDeleteBulk={(name) => setToast(`Deleted selection “${name}”`)} />}
                {leftPanel === "snapshots" && <HistoryList key={`hist-${epoch}`} onReverted={onApplied} readOnly={viewingOld} />}
                {leftPanel === "recipes" && <RecipesPanel onApplied={onApplied} readOnly={viewingOld} onIoStudio={(i, r) => { setIoRecipe(r); setIoOpen(i); }}
                  onLoadOps={(ops) => { setQueue((q) => [...q, ...ops]); openChangeSet(); setToast(`${ops.length} operation(s) added to the Change set`); }} />}
                {leftPanel === "snapshots" && <SnapshotsPanel snaps={snaps} current={summary.snapshot_id} latest={latestId} onSwitch={switchSnapshot}
                  autoSnap={autoSnap} onAutoSnap={toggleAutoSnap} onCleaned={(n, msg) => { logOut(msg); setToast(msg); if (n) onApplied(); }} />}
              </div>
            </aside>
            <div className="splitv" title="Drag to resize" onMouseDown={(e) => { const w0 = lw; drag((dx) => setLw(Math.max(200, Math.min(560, w0 + dx))))(e); }} />
          </>
        )}

        {/* ------------------------------------------------------------ editors + bottom dock */}
        <section className="centercol">
          <div className="editors" ref={editorsRef}>
            <div className="egroup" data-testid="group-1" style={split ? { flex: `0 0 ${splitPct}%` } : undefined}>
              {tabStrip(1)}
              <div className="egbody">
                <div className={`schem-wrap${ipOver ? " ip-over" : ""}`} style={{ display: active1.kind === "schematic" ? "flex" : "none" }} data-testid="schem-wrap"
                     onDragOver={(e) => { if (viewingOld || !e.dataTransfer.types.includes(IP_DRAG)) return; e.preventDefault(); e.dataTransfer.dropEffect = "copy"; setIpOver(true); }}
                     onDragLeave={(e) => { if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setIpOver(false); }}
                     onDrop={(e) => { setIpOver(false); const raw = e.dataTransfer.getData(IP_DRAG); if (!raw || viewingOld) return; e.preventDefault();
                       const d = JSON.parse(raw); const nid = (e.target as HTMLElement).closest(".react-flow__node")?.getAttribute("data-id"); const hit = editCtx.graph?.nodes.find((n) => n.id === nid && n.kind === "instance" && n.group_size === 1); const tgt = hit ? (hit.members[0] ?? hit.id) : scope;
                       setIpDrop({ name: d.name, version: d.version, parent: tgt, seq: Date.now() }); setLeftPanel("ip"); setLeftOpen(true);
                       setToast(`${d.name} ${d.version} -> ${tgt} (drop on an instance puts it inside; on the canvas, in this level): fill the parameters / connections (or leave them open) and Preview`); }}>
                  <div className="toolbar" data-testid="breadcrumbs">
                    {breadcrumbs(scope).map((b, i, arr) => (
                      <span key={b.path}>
                        <a className={i === arr.length - 1 ? "crumb last" : "crumb"} data-testid={`crumb-${b.path}`}
                           onClick={() => { setSelection({ type: "instance", path: b.path }); setScopeTo(b.path); }}>{b.label}</a>
                        {i < arr.length - 1 && <span className="sep"> › </span>}
                      </span>
                    ))}
                    </div>
                  <div className="toolbar edit-toolbar" data-testid="edit-toolbar">
                    <span className="toolbar-tools">
                      <span className="tb-group"><button className="tool-btn" data-testid="tb-undo" disabled={viewingOld} title="Undo the last applied change (Ctrl+Z): reverts its change set and recompiles" onClick={undoLast}>Undo</button>
                      <button className="tool-btn" data-testid="tb-redo" disabled={viewingOld || !redoTop} title={redoTop ? `Redo (Ctrl+Y / Ctrl+Shift+Z): apply ${redoTop.plan_id} again (${redoStack.length} in stack)` : "Nothing to redo: Redo puts back an undone change"} onClick={redoLast}>Redo{redoStack.length > 1 ? ` (${redoStack.length})` : ""}</button>
                      <button className={`tool-btn cs-btn ${queue.length ? "has-items cs-validate" : ""}`} data-testid="tb-pending" disabled={viewingOld} title="Pending Change set: review, validate and apply queued changes all at once" onClick={() => openChangeSet()}>Pending ({queue.length}){queue.length ? " · Validate" : ""}</button>
                      <button className="tool-btn" data-testid="tb-review-diff" title="Review RTL diff: every change to the design's files since the baseline build, by SoC Builder or outside it" onClick={() => setReviewOpen(true)}>Review RTL diff</button></span>
                      {trace && <button className="tool-btn trace-clear-btn" data-testid="tb-clear-trace" title="Clear trace highlight on the schematic (Esc)" onClick={() => setTrace(null)}>Clear highlight ×</button>}
                      {toolActions(editCtx).map((a) => <button key={a.id} className="tool-btn" data-testid={`tb-${a.id}`} disabled={viewingOld || !!a.disabled} title={a.disabled ?? a.title} onClick={a.run}>{a.label}</button>)}
                      <button data-testid="tb-build-menu" disabled={viewingOld} title="Build structure: clone, wrap in a new module, group, new module (select instances with Ctrl+click; the same actions are in the right-click menus)"
                              onClick={(e) => { const r = e.currentTarget.getBoundingClientRect(); setMenu({ x: r.left, y: r.bottom + 2, title: "Build structure", items: buildMenu(editCtx) }); }}>Build {"\u25be"}</button>
                      <span className="seg" data-testid="view-mode">
                        <button className={!detail ? "on" : ""} data-testid="view-grouped" onClick={() => setDetail(false)}
                                title="Ports grouped, wires bundled">Grouped</button>
                        <button className={detail ? "on" : ""} data-testid="view-pins" onClick={() => setDetail(true)}
                                title="Every port as a pin with exact bits; drag from a pin to another to connect">Pins</button>
                      </span>
                      <span className="seg" data-testid="logic-detail" title="Logic Detail: how the glue logic of this scope is drawn"><button className={logicLevel === "abstract" ? "on" : ""} data-testid="logic-abstract" onClick={() => setLogicLevel("abstract")} title="Collapsed glue logic (default)">Abstract</button><button className={logicLevel === "functional" ? "on" : ""} data-testid="logic-functional" disabled={!scope} onClick={() => setLogicLevel("functional")} title="Functional groups of this scope's glue logic (derived from the operator structure, never from names)">Functional</button><button className={logicLevel === "detailed" ? "on" : ""} data-testid="logic-detailed" disabled={!scope} onClick={() => setLogicLevel("detailed")} title="Operator-level schematic of this scope's glue logic">Detailed</button></span>
                      {detail && (
                        <>
                          <input className="pinq" data-testid="pin-filter" style={{ width: 280 }}
                                 placeholder="pin / net, or name:clk* dir:input state:open width:1 def:… inst:…"
                                 title={PATTERN_HELP + "\nFilters (as in Pattern Search): name:  dir:input|output|inout  state:open|connected  unconnected  width:N  def:module  inst:instance; combine with spaces (AND).\nkind: scope: driver: are answered by Pattern Search: press Bulk…"}
                                 value={pinQ} onChange={(e) => setPinQ(e.target.value)}
                                 onKeyDown={(e) => { if (e.key === "Escape") setPinQ(""); }} />
                          <button data-testid="pin-bulk" disabled={!scope}
                                  title="Open this filter in Pattern Search & Bulk Selection (whole hierarchy below this view; select and edit in bulk)"
                                  onClick={() => {
                                    const t = pinQ.trim();
                                    const words = t ? t.split(/\s+/).map((w) => (/^inst:/i.test(w) ? `scope:${scope}.${w.slice(5)}` : w)) : [];
                                    if (!words.some((w) => /^kind:/i.test(w))) words.unshift("kind:port");
                                    if (!words.some((w) => /^scope:/i.test(w))) words.push(`scope:${scope}`);
                                    if (unconnectedOnly && !words.some((w) => /^state:|^unconnected$/i.test(w))) words.push("state:open");
                                    setSearchInit({ query: words.join(" "), source: "" }); setSearchOpen(true);
                                  }}>Bulk…</button>
                          <label className="chk"><input type="checkbox" data-testid="pin-unconnected" checked={unconnectedOnly}
                            onChange={(e) => setUnconnectedOnly(e.target.checked)} /> unconnected only</label>
                        </>
                      )}
                      <span className="sch-help-wrap">
                        <button className={`tool-btn sch-help-btn${schHelpOpen ? " on" : ""}`} data-testid="sch-help-btn"
                                title="Schematic shortcuts & editing tips" onClick={() => setSchHelpOpen((v) => !v)}>?</button>
                        {schHelpOpen && (
                          <div className="sch-help-pop" data-testid="sch-hint" onMouseLeave={() => setSchHelpOpen(false)}>
                            <div className="sch-help-title">Schematic shortcuts <button className="pbd-x" onClick={() => setSchHelpOpen(false)}>×</button></div>
                            <ul>
                              <li><b>Right-click</b> pin, wire, instance or canvas: edit &amp; inspect actions</li>
                              <li><b>Ctrl+click</b>: multi-select pins or instances</li>
                              <li><b>Ctrl+F</b>: find on schematic</li>
                              <li><b>Drag pin → pin</b> (Pins view): connect; drop on selected pin: fan out</li>
                              <li><b>Alt+drag instance</b> onto sibling / parent crumb: move into / out</li>
                              <li><b>Ctrl+G / Ctrl+Shift+G</b>: group / ungroup selected instances</li>
                              <li><b>Alt+← / Alt+→ / Alt+↑</b>: scope Back / Forward / Up</li>
                              <li><b>Del</b>: disconnect / remove · <b>Esc</b>: clear selection &amp; highlight</li>
                              <li><b>Ctrl+Z / Ctrl+Y</b>: undo / redo · <b>Ctrl+W</b>: close tab</li>
                            </ul>
                          </div>
                        )}
                      </span>
                    </span>
                  </div>
                  <SelectionBar c={editCtx} onMenu={setMenu} />
                  <div style={{ display: logicLevel !== "abstract" ? "none" : "contents" }}>
                  <Schematic key={`sch-${epoch}`} onLogic={() => setLogicLevel("functional")} scope={scope} expanded={expanded} trace={trace} selectedPath={selectedInstance ?? (selection?.type === "endpoint" ? parentPath(selection.path) : null)}
                             selPins={selPins} selNodes={selNodes} onPinClick={onPinClick} onNodeSelect={onNodeSelect} onContext={onContext}
                             onDropOnNode={viewingOld ? undefined : onDropOnNode} onDropOnCrumb={onDropOnCrumb} onSelectNodes={(ids) => editCtx.onSelectNodes(ids)}
                             selectedEdgeId={edge?.id ?? null} onSelectInstance={(p) => setSelection({ type: "instance", path: p })}
                             onSelectEdge={onSelectEdge} onToggle={onToggle} onDrill={onDrill} onGraph={setGraph} onLaid={(d) => { dossierSch.current = d; }}
                             detail={detail} pinFilter={{ q: pinQLive, unconnectedOnly }} selectedPin={selectedPin}
                             onSelectPin={onSelectPin} onDraw={onDraw} onIssues={onIssues} focus={focus}
                             onShowRtl={(p) => { setSelection({ type: "endpoint", path: p }); onOpenSource(p); }} />
                  </div>
                  {logicLevel !== "abstract" && scope && (<div className="schematic" data-testid="logic-pane">
                    <LogicView key={scope} level={logicLevel} instance={scope} onOpenRtl={openLogicRtl}
                               onSelectNode={(node) => { if (node && scope && node.op === "SIGNAL" && node.label) setSelection({ type: "endpoint", path: `${scope}.${node.label}` }); }} />
                  </div>)}
                </div>
                {active1.kind !== "schematic" && tabContent(active1)}
              </div>
            </div>
            {split && (
              <>
                <div className="splitv" title="Drag to resize split" onMouseDown={(e) => {
                  const pct0 = splitPct;
                  const totalW = editorsRef.current?.getBoundingClientRect().width || 1000;
                  drag((dx) => setSplitPct(Math.max(20, Math.min(80, pct0 + (dx / totalW) * 100))))(e);
                }} />
                <div className="egroup" data-testid="group-2" style={{ flex: "1 1 0" }}>
                  {tabStrip(2)}
                  <div className="egbody">{active2 ? tabContent(active2) : <div className="empty">Open a file from the Explorer, or pick a tab above, to show it here.</div>}</div>
                </div>
              </>
            )}
          </div>

          <div className="splith" title="Drag to resize" onMouseDown={(e) => { const h0 = bh; drag((_dx, dy) => setBh(Math.max(90, Math.min(560, h0 - dy))))(e); }} />
          <section className="dock bdock" data-testid="bottom" style={{ height: bottomOpen ? bh : 30 }}>
            <div className="tabs bd-tabs">
              <button className={bottomOpen && bottomTab === "problems" ? "on" : ""} data-testid="tab-issues" onClick={() => { setBottomTab("problems"); setBottomOpen(true); }}>Problems ({allFindings.length})</button>
              <button className={bottomOpen && bottomTab === "output" ? "on" : ""} data-testid="tab-output" onClick={() => { setBottomTab("output"); setBottomOpen(true); }}>Output</button>
              <button className={bottomOpen && bottomTab === "connections" ? "on" : ""} data-testid="tab-connections" onClick={() => { setBottomTab("connections"); setBottomOpen(true); }}>Connections</button>
              <button className="etab-act right" data-testid="bottom-toggle" title="Minimise / restore" onClick={() => setBottomOpen(!bottomOpen)}>{bottomOpen ? "▾" : "▴"}</button>
            </div>
            {bottomOpen && (
              <div className="tab-body">
                {bottomTab === "problems" && <ProblemsView findings={findings} onOpenFinding={onOpenFinding} filter={problemFilter} only={problemSev}
                  scope={scope} project={summary.project} snapshotId={summary.snapshot_id}
                  onTrace={(ep) => onTrace(ep, "both", true, false)} onChanged={reloadFindings} readOnly={viewingOld} />}
                {bottomTab === "output" && <OutputPanel lines={log} />}
                {bottomTab === "connections" && <Connections edge={edge} onSelectEndpoint={onSelectEndpoint} />}
              </div>)}
          </section>
        </section>

        {/* ------------------------------------------------------------ right inspector */}
        {rightOpen && (
          <>
            <div className="splitv" title="Drag to resize" onMouseDown={(e) => { const w0 = rw; drag((dx) => setRw(Math.max(240, Math.min(620, w0 - dx))))(e); }} />
            <aside className="dock rdock" style={{ width: rw }} data-testid="inspector">
              <div className="tabs rd-tabs">
                {(["properties", "outline", "connectivity"] as RightTab[]).map((t) => (
                  <button key={t} className={rightTab === t ? "on" : ""} data-testid={`rt-${t}`} onClick={() => setRightTab(t)}>{t[0].toUpperCase() + t.slice(1)}</button>))}
                <button className="etab-act right" title="Close" onClick={() => setRightOpen(false)}>›</button>
              </div>
              <div className="dock-body">
                {rightTab === "properties" && <Properties key={`props-${epoch}`} selection={selection} onSelectEndpoint={onSelectEndpoint} onTrace={onTrace}
                  onOpenSource={onOpenSource} onDrill={onDrill} onConnect={onConnect} onDesign={(k, i) => openDesign(k, i)}
                  onPortMap={openPortMap} onConnectivity={openInstConnectivity} onLogicDetail={openLogicDetail} onIoStudio={(p: string) => setIoOpen(p)} onSpecStudio={openSpec} onPathFrom={(p) => openPathFinder(p)} onChangeSet={(m, i) => openChangeSet(m, i)}
                  onBulkFrom={viewingOld ? undefined : openBulkFrom} onIssues={onIssues} onEdit={viewingOld ? undefined : runEdit} />}
                {rightTab === "outline" && <OutlinePanel selection={selection} onSelect={(p) => { onSelectEndpoint(p); setRightTab("connectivity"); }} />}
                {rightTab === "connectivity" && <ConnectivityPanel selection={selection} onOpenInstanceConnectivity={openInstConnectivity} onSelectEndpoint={onSelectEndpoint} />}
              </div>
            </aside>
          </>
        )}
      </div>

      <footer className="statusbar" data-testid="statusbar">
        <span>{summary.project}</span><span>{summary.top}</span><span>Snapshot {summary.snapshot_id}</span>
        <span>{summary.compile_pass ? "Build complete" : "Build FAILED"}</span>
        <span className={issues ? "warn" : ""}>{issues ? `⚠ ${issues} issue${issues > 1 ? "s" : ""}` : "no issues"}</span>
        {activeFile && <span>{activeFile}</span>}
        <span className="right muted">{scope}</span>
      </footer>
      {searchOpen && scope && <SearchDialog scope={scope} readOnly={viewingOld} onApplied={onApplied} init={searchInit ?? undefined}
        onSelectObject={(p, kind) => showInSchematic(p, kind)}
        onOpenFile={(rel, line) => openRtlBeside({ object: "", rel_path: rel, start_line: line, start_col: 1, end_line: line, end_col: 1, origin: "direct", text: "", stale: false })}
        onClose={() => { setSearchOpen(false); setSearchInit(null); }} onTrace={(p) => onTrace(p, "drivers", true, false)} />}
      {tabMenu && (
        <div className="ctxmenu" data-testid="tab-ctx-menu" style={{ left: Math.min(tabMenu.x, window.innerWidth - 200), top: Math.min(tabMenu.y, window.innerHeight - 130) }}
             onClick={(e) => e.stopPropagation()}>
          <div className="cm-title">{tabMenu.tab.title}</div>
          <div className={`cm-item${tabMenu.tab.kind === "schematic" ? " dis" : ""}`} data-testid="tab-ctx-close"
               onClick={() => { if (tabMenu.tab.kind !== "schematic") { closeTab(tabMenu.tab.id); setTabMenu(null); } }}>
            Close
          </div>
          <div className={`cm-item${tabs.filter((x) => x.kind !== "schematic" && x.id !== tabMenu.tab.id).length === 0 ? " dis" : ""}`} data-testid="tab-ctx-close-others"
               onClick={() => {
                 if (tabs.some((x) => x.kind !== "schematic" && x.id !== tabMenu.tab.id)) {
                   closeOtherTabs(tabMenu.tab.id);
                   setTabMenu(null);
                 }
               }}>
            Close Others
          </div>
          <hr />
          <div className={`cm-item${tabMenu.tab.kind === "schematic" ? " dis" : ""}`} data-testid="tab-ctx-split"
               onClick={() => { if (tabMenu.tab.kind !== "schematic") { moveTabToSplit(tabMenu.tab, tabMenu.group); setTabMenu(null); } }}>
            {tabMenu.group === 1 ? "Move to Split" : "Move to Primary"}
          </div>
        </div>
      )}
      {reviewOpen && <div className="xmodal-bg" onClick={() => setReviewOpen(false)}>
          <div className="xmodal dlg wide" data-testid="review-diff-dlg" onClick={(e) => e.stopPropagation()}>
            <div className="dlg-head"><h4>Review RTL diff</h4><button data-testid="review-diff-close" onClick={() => setReviewOpen(false)}>x</button></div>
            <ChangeReports initial="review" onClose={() => setReviewOpen(false)} /></div></div>}
        {menu && <ContextMenu menu={menu} onClose={() => setMenu(null)} />}
      {toast && <div className="toast" data-testid="toast" onClick={() => setToast(null)}>{toast}</div>}
      {projectDlg && appState && <ProjectDialog mode={projectDlg} state={appState} autoOpen={projectDlg === "open" ? launch : undefined}
        onClose={() => { setProjectDlg(null); if (launch) { setLaunch(undefined); window.history.replaceState(null, "", window.location.pathname); } }}
        onOpened={reloadOnProject} />}
      {remoteDlg && <RemoteDialog onClose={() => setRemoteDlg(false)} />}
      {dialog && <DesignDialog kind={dialog.kind} instance={dialog.instance} onClose={() => setDialog(null)} onApplied={onApplied} />}
      {palette && <CommandPalette mode={palette} onClose={() => setPalette(null)} commands={commands}
        onOpenInstance={(p) => { setSelection({ type: "instance", path: p }); setScopeTo(parentPath(p) ?? p); setLogicLevel("abstract"); setA1("schematic"); setRightTab("properties"); setRightOpen(true); }}
        onOpenFile={onOpenFile} />}
      {vsysOpen && <VirtualSystem start={selectedInstance ?? undefined} onApplied={onApplied} hidden={vsysHidden} onClose={() => { setVsysOpen(false); setVsysHidden(false); }} onHelp={setHelpDoc}
        onIoStudio={(i) => { setVsysHidden(true); setIoRecipe(undefined); setIoOpen(i); }} />}
      {ioOpen !== false && <IoStudio instance={ioOpen} recipe={ioRecipe} onClose={() => { setIoOpen(false); setIoRecipe(undefined); setVsysHidden(false); }} onHelp={setHelpDoc}
        onBack={vsysOpen && vsysHidden ? () => { setIoOpen(false); setVsysHidden(false); } : undefined} />}
      {helpDoc && <HelpViewer name={helpDoc} onClose={() => setHelpDoc(null)} onOpen={setHelpDoc} />}
      {specOpen && <SpecPanel onClose={() => setSpecOpen(false)} instance={specFor ?? selectedInstance} schematic={dossierSch.current} onHelp={() => setHelpDoc("gui-spec")} />}
      {exportOpen && <ExportWorkspace onClose={() => setExportOpen(false)} initialRoot={selectedInstance} defaultSnapshot={summary.snapshot_id} scope={scope ?? null} schematic={dossierSch.current}
        onIoStudio={(p) => setIoOpen(p)} onSpecStudio={openSpec} refresh={(ioOpen !== false ? 1 : 0) + (specOpen ? 2 : 0)} />}
    </div>
  );
}
