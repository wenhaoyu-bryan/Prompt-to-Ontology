import { useMemo, useId, useState } from "react";
import { Button, Grid } from "antd";
import {
  ReactFlow,
  ReactFlowProvider,
  Background,
  Controls,
  EdgeLabelRenderer,
  Handle,
  Position,
  useReactFlow,
} from "@xyflow/react";
import dagre from "@dagrejs/dagre";
import "@xyflow/react/dist/style.css";

// Use Dagre's full routes, including label boxes, parallel relations and self-links.
// Cards are fixed in place so a click, focus or selection never moves a port.
function Card({ data }) {
  return (
    <>
      <Handle type="target" position={Position.Left} />
      {data.content}
      <Handle type="source" position={Position.Right} />
    </>
  );
}

function Route({ data }) {
  const { path, marker, active, dashed, action, label, x, y, width } = data;
  return (
    <>
      <path
        d={path}
        fill="none"
        className={"gv-edge" + (active ? " active" : "")}
        strokeDasharray={dashed ? "5 4" : undefined}
        markerEnd={"url(#" + marker + ")"}
      />
      {label && (
        <EdgeLabelRenderer>
          <button
            type="button"
            className={"gv-tag nodrag nopan" + (active ? " active" : "")}
            onClick={action}
            title={label}
            style={{ width, transform: "translate(-50%, -50%) translate(" + x + "px, " + y + "px)" }}
          >
            {label}
          </button>
        </EdgeLabelRenderer>
      )}
    </>
  );
}
const nodeTypes = { card: Card },
  edgeTypes = { route: Route };
function arrange(cards, edges, direction, marker) {
  const graph = new dagre.graphlib.Graph({ multigraph: true });
  graph.setGraph({
    rankdir: direction,
    nodesep: 34,
    ranksep: 40,
    edgesep: 20,
    marginx: 8,
    marginy: 8,
  });
  graph.setDefaultEdgeLabel(() => ({}));
  const ids = new Map(cards.map((card, i) => [card.id, String(i)]));
  for (const card of cards) graph.setNode(ids.get(card.id), { width: card.width, height: card.height });
  const valid = edges.filter((e) => ids.has(e.source) && ids.has(e.target));
  valid.forEach((edge, i) =>
    graph.setEdge(
      ids.get(edge.source),
      ids.get(edge.target),
      {
        width: edge.label ? Math.min(170, edge.label.replace(/[^\x00-\x7F]/g, "xx").length * 7 + 23) : 0,
        height: edge.label ? 24 : 0,
        labelpos: "c",
      },
      String(i),
    ),
  );
  dagre.layout(graph);
  return {
    nodes: cards.map((card, i) => {
      const { x, y, width, height } = graph.node(String(i));
      return {
        id: String(i),
        type: "card",
        position: { x: x - width / 2, y: y - height / 2 },
        width,
        height,
        data: card,
      };
    }),
    edges: valid.map((edge, i) => {
      const source = ids.get(edge.source),
        target = ids.get(edge.target);
      const route = graph.edge(source, target, String(i));
      return {
        id: "e" + i,
        source,
        target,
        type: "route",
        data: { ...edge, marker, ...route, path: "M" + route.points.map((p) => p.x + "," + p.y).join(" L") },
      };
    }),
  };
}
const fit = { padding: 0.08, maxZoom: 1.12 };
function Diagram({ cards, edges, direction, zh }) {
  const marker = "arrow" + useId().replace(/\W/g, "");
  const data = useMemo(() => arrange(cards, edges, direction, marker), [cards, edges, direction, marker]);
  const { fitView } = useReactFlow();
  return (
    <ReactFlow
      {...data}
      nodeTypes={nodeTypes}
      edgeTypes={edgeTypes}
      nodesDraggable={false}
      nodesConnectable={false}
      elementsSelectable={false}
      nodesFocusable={false}
      edgesFocusable={false}
      deleteKeyCode={null}
      minZoom={0.08}
      maxZoom={2}
      fitView
      fitViewOptions={fit}
      attributionPosition="top-left"
    >
      <svg width="0" height="0" aria-hidden="true">
        <defs>
          <marker
            id={marker}
            viewBox="0 0 10 10"
            refX="10"
            refY="5"
            markerWidth="6"
            markerHeight="6"
            orient="auto-start-reverse"
          >
            <path d="M0,0 L10,5 L0,10 Z" fill="var(--gv-sub)" />
          </marker>
        </defs>
      </svg>
      <Background gap={22} size={1} color="var(--gv-line)" />
      <Controls
        position="bottom-right"
        orientation="horizontal"
        showInteractive={false}
        onFitView={() => fitView(fit)}
        aria-label={zh ? "画布操作" : "Canvas controls"}
      />
    </ReactFlow>
  );
}
export default function Canvas({ cards, edges, direction = "LR", zh }) {
  // Reset the viewport only on structural changes. Selecting a detail keeps zoom and pan.
  const { md } = Grid.useBreakpoint();
  const [showCanvas, toggle] = useState(false);
  if (md === false) {
    const flip = (
      <Button block onClick={() => toggle(!showCanvas)}>
        {showCanvas ? (zh ? "返回卡片" : "Back to cards") : zh ? "展开完整画布" : "Open canvas"}
      </Button>
    );
    return showCanvas ? (
      <>
        {flip}
        <div className="gv-canvas">
          <ReactFlowProvider>
            <Diagram {...{ cards, edges, direction: "TB", zh }} />
          </ReactFlowProvider>
        </div>
      </>
    ) : (
      <div className="gv-stack">
        {flip}
        {cards.map((c) => (
          <div key={c.id} style={{ height: c.height, position: "relative" }}>
            {c.content}
          </div>
        ))}
        {edges
          .filter((e) => e.label)
          .map((e, i) => (
            <button key={i} className="gv-row" onClick={e.action}>
              <span>
                {e.source} → {e.target}
              </span>
              <span>{e.label}</span>
            </button>
          ))}
      </div>
    );
  }
  const key = JSON.stringify([
    direction,
    cards.map((c) => [c.id, c.height]),
    edges.map((e) => [e.source, e.target]),
  ]);
  return (
    <div className="gv-canvas">
      <ReactFlowProvider key={key}>
        <Diagram {...{ cards, edges, direction, zh }} />
      </ReactFlowProvider>
    </div>
  );
}
