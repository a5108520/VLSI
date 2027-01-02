/** Undo / redo of a text being edited, and a copy kept in the browser until it is saved (crash recovery). */
import { useEffect, useRef, useState } from "react";

const STEPS = 30, PREFIX = "socbuilder.draft.";

export function useDraftHistory(key: string, draft: string, saved: string, setDraft: (text: string) => void) {
  const past = useRef<string[]>([]), future = useRef<string[]>([]), last = useRef(draft), at = useRef(0), owner = useRef(key);
  const [recover, setRecover] = useState<string | null>(null);
  useEffect(() => {   // another text is opened: a fresh history, and what was left unsaved of this one
    owner.current = key; past.current = []; future.current = []; last.current = draft;
    const kept = key ? localStorage.getItem(PREFIX + key) : null;
    setRecover(kept !== null && kept !== saved ? kept : null);
  }, [key]);
  useEffect(() => {
    if (!key || owner.current !== key || draft === last.current) return;
    const now = Date.now();
    if (now - at.current > 800 || !past.current.length) past.current = [...past.current, last.current].slice(-STEPS);   // one step per pause
    at.current = now; future.current = []; last.current = draft;
    if (draft === saved) localStorage.removeItem(PREFIX + key);
    else try { localStorage.setItem(PREFIX + key, draft); } catch { /* storage full: editing goes on */ }
  }, [draft]);
  useEffect(() => { if (key && draft === saved) { localStorage.removeItem(PREFIX + key); setRecover(null); } }, [saved]);   // just saved
  const go = (from: typeof past, to: typeof past) => {
    const text = from.current.pop();
    if (text === undefined) return;
    to.current.push(draft); last.current = text; at.current = 0; setDraft(text);
  };
  return {
    undo: () => go(past, future), redo: () => go(future, past), recover,
    restore: () => { if (recover !== null) setDraft(recover); setRecover(null); },
    forget: () => { localStorage.removeItem(PREFIX + key); setRecover(null); },
  };
}
