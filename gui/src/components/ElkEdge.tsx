import { memo, useContext, useMemo } from "react";
import { BaseEdge, EdgeLabelRenderer, useStore, type EdgeProps } from "@xyflow/react";
import { midpoint, roundedPath, type LabelAt, type Pt } from "../layout";
import type { SchEdge } from "../types";
import { SchematicCtx } from "./Nodes";

/** Draws the orthogonal route ELK computed; the label is clickable and selects the connection. */
// in a big scope labels are unreadable (and costly: one HTML element each) when zoomed far out: hidden below this zoom
const LABEL_ZOOM = 0.45;
const zoomedOut = (s: { transform: [number, number, number] }) => s.transform[2] < LABEL_ZOOM;

function ElkEdgeImpl({ id, data, label, markerEnd, style, sourceX, sourceY, targetX, targetY }: EdgeProps) {
  const ctx = useContext(SchematicCtx);
  const far = useStore(zoomedOut);
  const d = data as { edge: SchEdge; points: Pt[]; labelAt?: LabelAt } | undefined;
  const at = d?.labelAt;
  const { path, mid } = useMemo(() => {
    const pts = d && d.points.length >= 2 ? d.points : [{ x: sourceX, y: sourceY }, { x: targetX, y: targetY }];
    return { path: roundedPath(pts, 8), mid: midpoint(pts) };
  }, [d, sourceX, sourceY, targetX, targetY]);
  return (
    <>
      <BaseEdge id={id} path={path} markerEnd={markerEnd} style={style} interactionWidth={16} />
      {label && !(far && ctx.big) && (
        <EdgeLabelRenderer>
          <div className={`edge-label nodrag nopan${at ? " at-pin" : ""}${d?.edge.signals?.[0]?.note ? " partial" : ""}`} data-testid={`edge-label-${id}`}
               title={d?.edge.signals?.[0]?.note ? `${label}\n${d.edge.signals[0].note}` : at ? String(label) : undefined}
               style={{ transform: at ? `translate(${at.dir > 0 ? 0 : -100}%, -100%) translate(${at.x + at.dir * 7}px, ${at.y + 1}px)`
                                      : `translate(-50%, -50%) translate(${mid.x}px, ${mid.y}px)` }}
               onClick={(e) => { e.stopPropagation(); if (d) ctx.onSelectEdge(d.edge); }}
               onDoubleClick={(e) => { e.stopPropagation(); const s = d?.edge.signals?.[0]; if (s && ctx.onShowRtl) ctx.onShowRtl(s.load.startsWith("<") ? s.driver : s.load); }}
               onContextMenu={(e) => { e.preventDefault(); e.stopPropagation(); if (d) { ctx.onSelectEdge(d.edge); ctx.onEdgeContext?.(d.edge, e.clientX, e.clientY); } }}>
            {label}
          </div>
        </EdgeLabelRenderer>
      )}
    </>
  );
}

export const ElkEdge = memo(ElkEdgeImpl);
export const edgeTypes = { elk: ElkEdge };
