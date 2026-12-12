/* Monochrome line icons (24x24, currentColor) in the style of VS Code's codicons: no emoji, they follow the theme. */
const P: Record<string, string> = {
  files: "M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z M14 3v5h5",
  // activity bar: one picture per job
  chip: "M7 7h10v10H7z M10 10h4v4h-4z M10 3v4 M14 3v4 M10 17v4 M14 17v4 M3 10h4 M3 14h4 M17 10h4 M17 14h4",   // design overview (the SoC)
  sources: "M9 3h6l4 4v10a1 1 0 0 1-1 1H9a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1z M15 3v4h4 M5 7v13a1 1 0 0 0 1 1h9 M11 11h5 M11 14h5",   // source files
  bus: "M3 7h5v10H3z M16 7h5v10h-5z M8 10.5h8 M8 13.5h8 M13 8.5l2 2-2 2 M11 11.5l-2 2 2 2",   // interfaces (a bus between two blocks)
  package: "M12 3l8 4.5v9L12 21l-8-4.5v-9z M4 7.5l8 4.5 8-4.5 M12 12v9 M8 5.3l8 4.5",   // IP package
  checklist: "M4 6.5l1.8 1.8L9 5 M12 7h8 M4 12.5l1.8 1.8L9 11 M12 13h8 M4 18h5 M12 19h8",   // saved selections
  camera: "M4 8h3.5l2-3h5l2 3H20v11H4z M12 10.5a3.2 3.2 0 1 0 0 6.4 3.2 3.2 0 0 0 0-6.4z",   // snapshots
  compare: "M4 4h6v16H4z M14 4h6v16h-6z M10.5 9h3 M12 7.5l1.5 1.5-1.5 1.5 M13.5 15h-3 M12 13.5L10.5 15l1.5 1.5",   // compare two snapshots
  replay: "M4 6h12 M4 11h12 M4 16h6 M14 13.5l7 4-7 4z",   // recipes: saved changes, replayed
  hierarchy: "M9 3h6v5H9z M3 16h6v5H3z M15 16h6v5h-6z M12 8v4 M6 16v-4h12v4",
  puzzle: "M10 4a2 2 0 1 1 4 0v2h4v4h-2a2 2 0 1 0 0 4h2v4H6v-4h2a2 2 0 1 0 0-4H6V6h4z",
  plug: "M9 3v5 M15 3v5 M6 8h12v4a6 6 0 0 1-12 0z M12 18v3",
  layers: "M12 3l9 5-9 5-9-5z M3 13l9 5 9-5",
  history: "M3 12a9 9 0 1 0 3-6.7 M3 4v5h5 M12 7v5l3 2",
  recipe: "M9 3h6v3H9z M6 5H5v16h14V5h-1 M8 11h2 M12 11h4 M8 15h2 M12 15h4",
  search: "M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14z M21 21l-5-5",
  export: "M12 15V3 M7 8l5-5 5 5 M4 15v5h16v-5",
  sun: "M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8z M12 2v2 M12 20v2 M2 12h2 M20 12h2 M5 5l1.5 1.5 M17.5 17.5L19 19 M5 19l1.5-1.5 M17.5 6.5L19 5",
  moon: "M20 14a8 8 0 1 1-10-10 6 6 0 0 0 10 10z",
  play: "M7 4l13 8-13 8z",
  back: "M15 5l-7 7 7 7",
  split: "M3 4h18v16H3z M12 4v16",
  chevronDown: "M6 9l6 6 6-6",
  chevronUp: "M6 15l6-6 6 6",
  chevronLeft: "M15 5l-7 7 7 7",
  chevronRight: "M9 5l7 7-7 7",
  close: "M6 6l12 12 M18 6L6 18",
  code: "M8 7l-5 5 5 5 M16 7l5 5-5 5 M14 4l-4 16",
  schematic: "M3 5h6v5H3z M15 14h6v5h-6z M9 7.5h3v9h3",
  trace: "M4 18c4 0 4-12 8-12s4 12 8 12 M20 18h0",
  dashboard: "M3 3h8v10H3z M13 3h8v6h-8z M13 11h8v10h-8z M3 15h8v6H3z",
  diff: "M6 3v12 M6 21a2 2 0 1 0 0-4 2 2 0 0 0 0 4z M18 3a2 2 0 1 0 0 4 2 2 0 0 0 0-4z M18 7v4a4 4 0 0 1-4 4H6",
  route: "M6 19a2 2 0 1 0 0-4 2 2 0 0 0 0 4z M18 9a2 2 0 1 0 0-4 2 2 0 0 0 0 4z M8 17h7a3 3 0 0 0 0-6H9a3 3 0 0 1 0-6h7",
  table: "M3 4h18v16H3z M3 10h18 M3 15h18 M9 4v16",
  // activity bar set: drawn on one 24px grid, 1.5 stroke, few strokes each (codicon style)
  "a-overview": "M7.5 6h9A1.5 1.5 0 0 1 18 7.5v9a1.5 1.5 0 0 1-1.5 1.5h-9A1.5 1.5 0 0 1 6 16.5v-9A1.5 1.5 0 0 1 7.5 6z M10 10h4v4h-4z M10 3v3 M14 3v3 M10 18v3 M14 18v3 M3 10h3 M3 14h3 M18 10h3 M18 14h3",
  "a-hierarchy": "M9.5 3.5h5v4h-5z M3.5 16.5h5v4h-5z M15.5 16.5h5v4h-5z M12 7.5v4.5 M6 16.5V14a2 2 0 0 1 2-2h8a2 2 0 0 1 2 2v2.5",
  "a-files": "M9 3h6l4 4v10.5a1.5 1.5 0 0 1-1.5 1.5H9a1.5 1.5 0 0 1-1.5-1.5v-13A1.5 1.5 0 0 1 9 3z M15 3v4h4 M4.5 7.5v12A1.5 1.5 0 0 0 6 21h9",
  "a-search": "M13.5 3.5a7 7 0 1 1 0 14 7 7 0 0 1 0-14z M8.5 15.5L3.5 20.5",
  "a-interfaces": "M3.5 7h4v10h-4z M16.5 7h4v10h-4z M7.5 10h9 M7.5 14h9",
  "a-ip": "M12 3l8 4.5v9L12 21l-8-4.5v-9z M4 7.5l8 4.5 8-4.5 M12 12v9",
  "a-sets": "M4 6.5l1.5 1.5 3-3 M11.5 6.5h8.5 M4 12.5l1.5 1.5 3-3 M11.5 12.5h8.5 M4.5 18.5h3 M11.5 18.5h8.5",
  "a-snapshots": "M4 12a8 8 0 1 0 2.4-5.7 M4 3.5v4h4 M12 8v4.5l3 2",
  "a-diff": "M6 4a2 2 0 1 1 0 4 2 2 0 0 1 0-4z M18 16a2 2 0 1 1 0 4 2 2 0 0 1 0-4z M6 8v6a2 2 0 0 0 2 2h4 M10 14l2 2-2 2 M18 16v-6a2 2 0 0 0-2-2h-4 M14 6l-2 2 2 2",
  "a-recipes": "M15 8V5.5A1.5 1.5 0 0 0 13.5 4h-8A1.5 1.5 0 0 0 4 5.5v13A1.5 1.5 0 0 0 5.5 20H10 M7.5 8.5h4.5 M7.5 12h2.5 M13.5 12.5l7 4.25-7 4.25z",
  "a-export": "M12 15V4 M8 8l4-4 4 4 M5 14v5a1.5 1.5 0 0 0 1.5 1.5h11A1.5 1.5 0 0 0 19 19v-5",
  gear: "M12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6z M12 2v3 M12 19v3 M2 12h3 M19 12h3 M5 5l2 2 M17 17l2 2 M5 19l2-2 M17 7l2-2",
};

export function Icon({ name, size = 18, stroke = 1.6 }: { name: keyof typeof P | string; size?: number; stroke?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={stroke} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d={P[name] ?? ""} />
    </svg>
  );
}
