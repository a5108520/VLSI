/** At export: what does not exist yet (IO definition, spec), each with "create" or "skip". Export is never blocked. */
import { useEffect, useState } from "react";
import { api } from "../api";

export function ExportMissing({ scope, refresh, onIo, onSpec }: {
  scope: string; refresh: number; onIo: (instance: string) => void; onSpec: (instance: string) => void;
}) {
  const [missing, setMissing] = useState<{ instance: string; io: string | null; spec: boolean } | null>(null);
  const [skip, setSkip] = useState<Record<string, boolean>>({});
  useEffect(() => {
    let current = true;
    setMissing(null);
    const timer = window.setTimeout(async () => {
      try {
        const instance = scope.trim() || (await api.hierarchy(undefined, 0))[0]?.path || "";
        if (!instance) return;
        const [mod, states, specs] = await Promise.all([api.instance(instance), api.ioStates(), api.specFor(instance)]);
        const has = states.states.some((s) => s.module === mod.definition);
        if (current) setMissing({ instance, io: has ? null : mod.definition, spec: !specs.specs.length });
      } catch { /* a scope that is not an instance: nothing to offer */ }
    }, 300);
    return () => { current = false; window.clearTimeout(timer); };
  }, [scope, refresh]);
  if (!missing) return null;
  const items = [
    ...(missing.io ? [{ key: "io", text: `No IO definition for module ${missing.io}.`, effect: "Skipped: the I/O comes from the RTL.", button: "Create in IO Studio", run: onIo }] : []),
    ...(missing.spec ? [{ key: "spec", text: `No specification for ${missing.instance}.`, effect: "Skipped: its sections say they are not written.", button: "Create in Spec Studio", run: onSpec }] : []),
  ];
  if (!items.length) return null;
  return (
    <div className="warnbox" data-testid="xd-missing">
      {items.map((m) => (
        <div key={m.key} data-testid={`xd-missing-${m.key}`} style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
          <span>{m.text}</span>
          {skip[m.key + missing.instance]
            ? <><span className="muted">{m.effect}</span><button className="small" onClick={() => setSkip({ ...skip, [m.key + missing.instance]: false })}>Undo skip</button></>
            : <><button className="small" onClick={() => m.run(missing.instance)}>{m.button}</button>
                <button className="small" onClick={() => setSkip({ ...skip, [m.key + missing.instance]: true })}>Skip</button></>}
        </div>
      ))}
    </div>
  );
}
