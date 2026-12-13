import { useEffect, useRef, useState } from 'react';
import { Button, Space, theme } from 'antd';
import { ZoomInOutlined, ZoomOutOutlined, ExpandOutlined } from '@ant-design/icons';
import Graph from 'graphology';
import forceAtlas2 from 'graphology-layout-forceatlas2';
import Sigma from 'sigma';
import { DEFAULT_EDGE_PROGRAM_CLASSES } from 'sigma/settings';
import { EdgeCurvedArrowProgram } from '@sigma/edge-curve';
import { NodeBorderProgram } from '@sigma/node-border';
import { DEFAULT_NODE_PROGRAM_CLASSES } from 'sigma/settings';
import { useThemeContext } from '../../providers/ThemeProvider';

/** Render only actual runtime nodes and edges; the parent owns filters and selection. */
export default function SigmaGraph({ data, mode, selectedId, highlightedEdges, onNodeSelect, onEdgeSelect, zh, palette, layout, labelHighlightedEdges = true }) {
  const hostRef = useRef(null);
  const sigmaRef = useRef(null);
  const selectedRef = useRef(selectedId);
  const callbacks = useRef({ onNodeSelect, onEdgeSelect });
  const [error, setError] = useState(false);
  const { token } = theme.useToken();
  const { mode: themeMode } = useThemeContext();
  const dark = themeMode === 'dark';
  callbacks.current = { onNodeSelect, onEdgeSelect };
  selectedRef.current = selectedId;

  useEffect(() => {
    const host = hostRef.current;
    if (!host || !data.nodes.length) return undefined;
    const graph = new Graph({ type: 'directed', multi: true, allowSelfLoops: true });
    const sorted = [...data.nodes].sort((a, b) => String(a.id).localeCompare(String(b.id)));
    const customTypes = layout && Object.keys(layout);
    const columns = Array.from({ length: customTypes ? customTypes.length + 1 : 5 }, () => []);
    sorted.forEach(node => {
      const type = node.objectType || node.type;
      const customColumn = customTypes?.indexOf(type);
      const column = customTypes
        ? (customColumn >= 0 ? customColumn : customTypes.length)
        : ['Brand', 'Species', 'LifeStage'].includes(type) ? 0 : type === 'PetFoodProduct' ? 1 : type === 'Ingredient' ? 2 : type === 'RiskRule' ? 3 : 4;
      columns[column].push(node);
    });
    const populated = columns.filter(column => column.length);
    const positions = new Map();
    populated.forEach((column, columnIndex) => column.forEach((node, index) => {
      const anchor = layout?.[node.objectType || node.type];
      positions.set(node.id, {
        x: anchor?.x ?? (columnIndex - (populated.length - 1) / 2) * 1.7,
        y: (anchor?.y ?? 0) + ((column.length - 1) / 2 - index) * (anchor?.spacing ?? 0.18),
      });
    }));
    sorted.forEach((node, index) => {
      const angle = 2 * Math.PI * index / sorted.length;
      const type = node.objectType || node.type;
      const position = mode === 'global' ? positions.get(node.id) : { x: Math.cos(angle), y: Math.sin(angle) };
      graph.addNode(String(node.id), {
        x: position.x, y: position.y,
        label: String(node.label || node.id), size: type === 'PetFoodProduct' ? 8 : 6,
        color: palette[type] || token.colorText, borderColor: token.colorBorderSecondary, type: 'border', typeName: type,
      });
    });
    const pairs = new Map();
    data.links.forEach(edge => {
      const key = JSON.stringify([String(edge.source), String(edge.target)].sort());
      if (!pairs.has(key)) pairs.set(key, []);
      pairs.get(key).push(edge);
    });
    pairs.forEach(edges => edges.sort((a, b) => String(a.id).localeCompare(String(b.id))));
    data.links.forEach(edge => {
      const source = String(edge.source); const target = String(edge.target);
      if (edge.id && graph.hasNode(source) && graph.hasNode(target) && !graph.hasEdge(String(edge.id))) {
        const siblings = pairs.get(JSON.stringify([source, target].sort()));
        const offset = siblings.indexOf(edge) - (siblings.length - 1) / 2;
        const curvature = offset * 0.3 * (source <= target ? 1 : -1);
        graph.addDirectedEdgeWithKey(String(edge.id), source, target, {
          label: edge.linkType || edge.relationship || '', size: 0.8, color: dark ? '#737370' : '#b8b8b4',
          type: curvature ? 'curvedArrow' : 'arrow', curvature,
        });
      }
    });
    if (mode !== 'global' && graph.order > 1 && graph.size > 0) {
      forceAtlas2.assign(graph, { iterations: 100, settings: { ...forceAtlas2.inferSettings(graph), gravity: 1 } });
    }
    let renderer;
    try {
      const drawLabel = (ctx, node) => {
        if (!node.label) return;
        if (host.clientWidth < 500 && selectedRef.current && !node.forceLabel) return;
        const limit = host.clientWidth < 500 ? 16 : mode === 'global' ? 20 : 30;
        const text = node.label.length > limit ? `${node.label.slice(0, limit - 1)}…` : node.label;
        ctx.font = '500 11px system-ui, sans-serif';
        const width = ctx.measureText(text).width + 12;
        const right = node.x + node.size + 6;
        const x = right + width > host.clientWidth - 8 ? Math.max(4, node.x - node.size - width - 6) : right;
        const y = node.y - 9;
        ctx.fillStyle = dark ? 'rgba(25, 25, 25, 0.92)' : 'rgba(255, 255, 255, 0.92)';
        ctx.beginPath(); ctx.roundRect(x, y, width, 18, 5); ctx.fill();
        ctx.fillStyle = token.colorText;
        ctx.fillText(text, x + 6, y + 12);
      };
      renderer = new Sigma(graph, host, {
        renderEdgeLabels: true, enableEdgeEvents: true, labelRenderedSizeThreshold: 6, stagePadding: 80,
        labelColor: { color: token.colorText }, labelFont: 'system-ui, sans-serif', labelSize: 11,
        defaultDrawNodeLabel: drawLabel, defaultDrawNodeHover: drawLabel,
        nodeProgramClasses: { ...DEFAULT_NODE_PROGRAM_CLASSES, border: NodeBorderProgram },
        defaultEdgeType: 'arrow', edgeProgramClasses: { ...DEFAULT_EDGE_PROGRAM_CLASSES, curvedArrow: EdgeCurvedArrowProgram },
        edgeLabelColor: { color: token.colorText }, zIndex: true,
      });
      sigmaRef.current = renderer;
      renderer.on('clickNode', ({ node }) => callbacks.current.onNodeSelect?.(node));
      renderer.on('clickEdge', ({ edge }) => callbacks.current.onEdgeSelect?.(edge));
      setError(false);
    } catch (err) {
      console.error('Graph renderer failed:', err);
      setError(true);
    }
    return () => { renderer?.kill(); sigmaRef.current = null; };
  }, [data, mode, token.colorText, token.colorBorderSecondary, dark, palette, layout]);

  useEffect(() => {
    const renderer = sigmaRef.current;
    if (!renderer) return;
    const emphasis = new Set(highlightedEdges || []);
    const focusNodes = new Set();
    emphasis.forEach(edge => {
      if (renderer.getGraph().hasEdge(edge)) {
        focusNodes.add(renderer.getGraph().source(edge));
        focusNodes.add(renderer.getGraph().target(edge));
      }
    });
    renderer.setSetting('nodeReducer', (node, attrs) => ({ ...attrs,
      size: node === selectedId ? attrs.size * 1.7 : attrs.size,
      color: node === selectedId ? (dark ? '#ffffff' : '#191919') : attrs.color,
      borderColor: node === selectedId ? (dark ? '#191919' : '#ffffff') : attrs.borderColor,
      forceLabel: node === selectedId || focusNodes.has(node),
    }));
    renderer.setSetting('edgeReducer', (edge, attrs) => ({ ...attrs,
      color: emphasis.has(edge) ? token.colorText : attrs.color,
      size: emphasis.has(edge) ? 2 : attrs.size,
      label: labelHighlightedEdges && emphasis.has(edge) ? attrs.label : '',
      forceLabel: labelHighlightedEdges && emphasis.has(edge), zIndex: emphasis.has(edge) ? 1 : 0,
    }));
    renderer.refresh();
  }, [data, selectedId, highlightedEdges, dark, token.colorText, labelHighlightedEdges]);

  return <div style={{ position: 'relative', height: '100%', minHeight: 430 }}>
    <div ref={hostRef} data-testid="sigma-graph" aria-label={zh ? '实例关系图' : 'Instance relationship graph'} style={{ position: 'absolute', inset: 0 }} />
    {error && <div role="alert" style={{ position: 'absolute', inset: 0, display: 'grid', placeItems: 'center', color: token.colorTextSecondary }}>{zh ? '图谱无法渲染，请检查浏览器图形支持。' : 'The graph could not render. Check browser graphics support.'}</div>}
    <Space.Compact style={{ position: 'absolute', right: 16, bottom: 16 }}>
      <Button aria-label={zh ? '放大' : 'Zoom in'} icon={<ZoomInOutlined />} onClick={() => sigmaRef.current?.getCamera().animatedZoom()} />
      <Button aria-label={zh ? '缩小' : 'Zoom out'} icon={<ZoomOutOutlined />} onClick={() => sigmaRef.current?.getCamera().animatedUnzoom()} />
      <Button aria-label={zh ? '适应画布' : 'Fit graph'} icon={<ExpandOutlined />} onClick={() => sigmaRef.current?.getCamera().animatedReset()} />
    </Space.Compact>
  </div>;
}
