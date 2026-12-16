// In-page dropdown lists for the Linux Qt window.
// There a native <select> list opens as a separate X11 popup window; with software rendering on ETX / VNC (no
// compositor) it can get the wrong size and keep growing as a white area next to the list. In that window the list is
// drawn inside the page instead. The <select> element itself stays: its value, React's onChange, the arrow keys on a
// closed select and Playwright's selectOption all work as before.
//   localStorage["sb.inpageSelect"] = "1" forces it on (any browser), "0" off.

interface OpenList { sel: HTMLSelectElement; box: HTMLDivElement; cleanup: () => void }
let current: OpenList | null = null;

function enabled(): boolean {
  try {
    const f = window.localStorage.getItem("sb.inpageSelect");
    if (f === "1") return true;
    if (f === "0") return false;
  } catch { /* storage not available */ }
  const ua = navigator.userAgent;
  return /QtWebEngine/i.test(ua) && /Linux|X11/i.test(ua);
}

function isPlain(t: EventTarget | null): t is HTMLSelectElement {
  return t instanceof HTMLSelectElement && !t.multiple && t.size <= 1 && !t.disabled;
}

/** Set the value the way a user would: React sees a real change event. */
function choose(sel: HTMLSelectElement, value: string): void {
  if (sel.value === value) return;
  const setter = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "value")?.set;
  if (setter) setter.call(sel, value); else sel.value = value;
  sel.dispatchEvent(new Event("change", { bubbles: true }));
}

function close(refocus: boolean): void {
  if (!current) return;
  const c = current;
  current = null;
  c.cleanup();
  c.box.remove();
  if (refocus) c.sel.focus();
}

function openFor(sel: HTMLSelectElement): void {
  close(false);
  const box = document.createElement("div");
  box.className = "sb-select-pop";
  box.setAttribute("role", "listbox");
  box.setAttribute("data-testid", "inpage-select");
  const items: HTMLDivElement[] = [];
  const opts: HTMLOptionElement[] = [];
  let idx = -1;

  const highlight = (i: number) => {
    if (idx >= 0 && items[idx]) items[idx].classList.remove("hl");
    idx = i;
    if (i >= 0 && items[i]) { items[i].classList.add("hl"); items[i].scrollIntoView({ block: "nearest" }); }
  };
  const move = (d: number) => {
    let i = idx;
    for (let k = 0; k < items.length; k++) {
      i = i < 0 ? (d > 0 ? 0 : items.length - 1) : (i + d + items.length) % items.length;
      if (!opts[i].disabled) { highlight(i); return; }
    }
  };
  const add = (o: HTMLOptionElement) => {
    const it = document.createElement("div");
    it.className = "sb-opt" + (o.disabled ? " dis" : "") + (o.selected ? " on" : "");
    it.textContent = o.label || o.text;
    it.setAttribute("role", "option");
    const i = items.length;
    if (!o.disabled) {
      it.addEventListener("mousedown", (e) => e.preventDefault());   // keep the focus on the select
      it.addEventListener("mousemove", () => { if (idx !== i) highlight(i); });
      it.addEventListener("click", () => { close(true); choose(sel, o.value); });
    }
    items.push(it);
    opts.push(o);
    box.appendChild(it);
    if (o.selected) idx = i;
  };
  for (const ch of Array.from(sel.children)) {
    if (ch instanceof HTMLOptGroupElement) {
      const h = document.createElement("div");
      h.className = "sb-optgroup";
      h.textContent = ch.label;
      box.appendChild(h);
      for (const c of Array.from(ch.children)) if (c instanceof HTMLOptionElement) add(c);
    } else if (ch instanceof HTMLOptionElement) {
      add(ch);
    }
  }

  // place it under the select (above it when there is more room there), never off screen
  document.body.appendChild(box);
  const r = sel.getBoundingClientRect();
  const below = window.innerHeight - r.bottom - 8;
  const above = r.top - 8;
  const up = below < 200 && above > below;
  box.style.minWidth = `${Math.round(r.width)}px`;
  box.style.maxHeight = `${Math.round(Math.max(120, Math.min(420, up ? above : below)))}px`;
  const h = box.offsetHeight;
  box.style.top = `${Math.round(up ? r.top - h - 2 : r.bottom + 2)}px`;
  box.style.left = `${Math.round(Math.max(4, Math.min(r.left, window.innerWidth - box.offsetWidth - 4)))}px`;
  if (idx >= 0) highlight(idx);

  const onDown = (e: MouseEvent) => { if (!box.contains(e.target as Node) && e.target !== sel) close(false); };
  const onKey = (e: KeyboardEvent) => {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") { move(e.key === "ArrowDown" ? 1 : -1); }
    else if (e.key === "Home") { idx = -1; move(1); }
    else if (e.key === "End") { idx = -1; move(-1); }
    else if (e.key === "Enter" || e.key === " ") {
      const o = idx >= 0 ? opts[idx] : null;
      close(true);
      if (o && !o.disabled) choose(sel, o.value);
    }
    else if (e.key === "Escape") { close(true); }
    else if (e.key === "Tab") { close(false); return; }   // let the focus move on
    else return;
    e.preventDefault();
    e.stopPropagation();   // Escape must not also close the dialog behind the list
  };
  const onScroll = (e: Event) => { if (!box.contains(e.target as Node)) close(false); };
  const onResize = () => close(false);
  document.addEventListener("mousedown", onDown, true);
  document.addEventListener("keydown", onKey, true);
  window.addEventListener("scroll", onScroll, true);
  window.addEventListener("resize", onResize);
  window.addEventListener("blur", onResize);
  current = {
    sel, box, cleanup: () => {
      document.removeEventListener("mousedown", onDown, true);
      document.removeEventListener("keydown", onKey, true);
      window.removeEventListener("scroll", onScroll, true);
      window.removeEventListener("resize", onResize);
      window.removeEventListener("blur", onResize);
    },
  };
}

let installed = false;

/** Call once at start-up. Does nothing outside the Linux Qt window (unless forced with localStorage). */
export function installInPageSelect(force?: boolean): boolean {
  if (installed || !(force ?? enabled())) return installed;
  installed = true;
  document.addEventListener("mousedown", (e) => {
    if (e.button !== 0 || !isPlain(e.target)) return;
    const sel = e.target;
    e.preventDefault();   // no native popup window
    sel.focus();
    if (current && current.sel === sel) close(true); else openFor(sel);
  }, true);
  document.addEventListener("keydown", (e) => {
    if (current || !isPlain(e.target)) return;
    const k = e.key;
    if (k === " " || k === "Enter" || k === "F4" || (e.altKey && (k === "ArrowDown" || k === "ArrowUp"))) {
      e.preventDefault();
      openFor(e.target);
    }
  }, true);
  return true;
}
