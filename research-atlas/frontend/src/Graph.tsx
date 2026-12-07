import { useEffect, useRef } from 'react';
import cytoscape from 'cytoscape';
import type { Core, ElementDefinition, StylesheetJson } from 'cytoscape';
import { Crosshair, Minus, Plus } from 'lucide-react';
import { useAppearance } from './appearance';

export interface MapNode { id: string; title: string; tone: 'paper' | 'seed' | 'metadata' | 'topic'; seed?: boolean }
export interface MapEdge { id: string; source: string; target: string }
interface Props {
  nodes: MapNode[]; edges: MapEdge[]; active: string | null; highlights?: string[];
  layout?: 'orbit' | 'grid'; onSelect: (id: string) => void; onEdge?: (id: string) => void;
}

const COMPACT_GRAPH_WIDTH = 600;
const DESKTOP_QUERY = '(min-width: 721px)';

function positions(nodes: MapNode[], layout: Props['layout'], compact: boolean) {
  if (layout === 'grid' || nodes.length > 16) {
    const columns = Math.ceil(Math.sqrt(nodes.length * (compact ? .75 : 1)));
    const spacing = compact ? 142 : 168;
    return nodes.map((_, i) => ({ x: i % columns * spacing, y: Math.floor(i / columns) * 115 }));
  }
  const seeds = nodes.filter(n => n.seed);
  const outer = nodes.filter(n => !n.seed);
  return nodes.map((node, i) => {
    if (nodes.length === 1) return { x: 0, y: 0 };
    const isSeed = node.seed && seeds.length < nodes.length;
    const group = isSeed ? seeds : outer.length ? outer : nodes;
    const index = group.findIndex(n => n.id === node.id);
    if (index < 0) return { x: (i - (seeds.length - 1) / 2) * 100, y: 0 };
    if (isSeed && group.length === 1) return { x: 0, y: 0 };
    const angle = -Math.PI / 2 + 2 * Math.PI * index / group.length;
    const radius = isSeed ? 68 + group.length * 7 : Math.max(158, group.length * 20);
    const spread = compact ? 1.28 : 2.05;
    return { x: Math.cos(angle) * radius * spread, y: Math.sin(angle) * radius * .68 };
  });
}

function fitGraph(cy: Core, compact: boolean) {
  if (!cy.elements().length) return;
  cy.fit(undefined, compact ? 25 : 36);
  if (cy.zoom() > 1.2) {
    cy.zoom(1.2);
    cy.center();
  }
}

function graphStyles(container: HTMLElement): StylesheetJson {
  const computed = getComputedStyle(container);
  const color = (token: string) => computed.getPropertyValue(`--graph-${token}`).trim();
  return [
    { selector: 'node', style: {
      width: 24, height: 24, label: 'data(label)', 'background-color': color('paper'),
      'border-width': 3, 'border-color': color('bg'), color: color('label'),
      'font-size': 12, 'font-weight': 600, 'text-wrap': 'wrap', 'text-max-width': '124px',
      'text-valign': 'bottom', 'text-margin-y': 8, 'text-outline-width': 3,
      'text-outline-color': color('bg'),
    } },
    { selector: 'node[tone = "seed"]', style: { 'background-color': color('seed') } },
    { selector: 'node[tone = "topic"]', style: { 'background-color': color('topic') } },
    { selector: 'node[tone = "metadata"]', style: { 'background-color': color('metadata') } },
    { selector: '.seed', style: { width: 35, height: 35, 'border-width': 5,
      'border-color': computed.getPropertyValue('--tone-soft').trim() } },
    { selector: 'edge', style: {
      width: 1.3, opacity: .8, 'line-color': color('edge'), 'target-arrow-color': color('edge'),
      'target-arrow-shape': 'triangle', 'arrow-scale': .8, 'curve-style': 'bezier',
    } },
    { selector: 'node.selected, node:active', style: { 'border-color': color('active'), 'border-width': 4 } },
    { selector: 'node.highlighted', style: { 'border-color': color('highlight'), 'border-width': 5 } },
    { selector: 'edge:selected', style: {
      'line-color': color('active'), 'target-arrow-color': color('active'), width: 2.5, opacity: 1,
    } },
  ];
}

export function Graph({ nodes, edges, active, highlights, layout = 'orbit', onSelect, onEdge }: Props) {
  const { colorMode, palette } = useAppearance();
  const host = useRef<HTMLDivElement>(null);
  const instance = useRef<Core | null>(null);
  const listeners = useRef({ onSelect, onEdge });
  listeners.current = { onSelect, onEdge };

  useEffect(() => {
    const container = host.current;
    if (!container) return;
    const desktop = window.matchMedia(DESKTOP_QUERY);
    const isCompact = () => desktop.matches && container.clientWidth < COMPACT_GRAPH_WIDTH;
    let compact = isCompact();
    const coords = positions(nodes, layout, compact);
    const elements: ElementDefinition[] = [
      ...nodes.map((node, i) => ({
        data: { ...node, label: node.title.length > 58 ? node.title.slice(0, 56) + '…' : node.title },
        position: coords[i], classes: node.seed ? 'seed' : '',
      })),
      ...edges.map(edge => ({ data: { ...edge } })),
    ];
    const cy = cytoscape({
      container, elements, layout: { name: 'preset', fit: false },
      minZoom: 0.12, maxZoom: 2.2, wheelSensitivity: 0.26,
      style: graphStyles(container),
    });
    instance.current = cy;
    fitGraph(cy, compact);
    cy.on('tap', 'node', e => listeners.current.onSelect(e.target.id()));
    cy.on('tap', 'edge', e => listeners.current.onEdge?.(e.target.id()));
    let width = container.clientWidth;
    let height = container.clientHeight;
    const observer = new ResizeObserver(() => {
      const nextWidth = container.clientWidth;
      const nextHeight = container.clientHeight;
      if (nextWidth === width && nextHeight === height) return;
      width = nextWidth;
      height = nextHeight;
      cy.resize();
      const nextCompact = isCompact();
      if (nextCompact !== compact) {
        compact = nextCompact;
        const coords = positions(nodes, layout, compact);
        const byId = new Map(nodes.map((node, index) => [node.id, coords[index]]));
        cy.nodes().positions(node => byId.get(node.id()) ?? node.position());
      }
      if (desktop.matches) fitGraph(cy, compact);
    });
    observer.observe(container);
    return () => { observer.disconnect(); cy.destroy(); instance.current = null; };
  }, [nodes, edges, layout]);

  useEffect(() => {
    if (instance.current && host.current) instance.current.style(graphStyles(host.current)).update();
  }, [colorMode, palette]);

  useEffect(() => {
    const cy = instance.current;
    if (!cy) return;
    cy.nodes().removeClass('selected highlighted');
    if (active) cy.getElementById(active).addClass('selected');
    highlights?.forEach(id => cy.getElementById(id).addClass('highlighted'));
  }, [active, highlights, nodes, edges, layout]);

  function zoom(factor: number) {
    const cy = instance.current;
    if (cy) cy.zoom({ level: cy.zoom() * factor, renderedPosition: { x: cy.width() / 2, y: cy.height() / 2 } });
  }
  function fit() {
    const cy = instance.current;
    if (cy) fitGraph(cy, window.matchMedia(DESKTOP_QUERY).matches && cy.width() < COMPACT_GRAPH_WIDTH);
  }
  return <>
    <div ref={host} className="graph-canvas" aria-label="Interactive research graph" />
    <div className="map-controls" role="group" aria-label="Graph controls">
      <button type="button" title="Zoom in" aria-label="Zoom in" onClick={() => zoom(1.25)}><Plus size={17} /></button>
      <button type="button" title="Zoom out" aria-label="Zoom out" onClick={() => zoom(.8)}><Minus size={17} /></button>
      <button type="button" title="Fit graph" aria-label="Fit graph" onClick={fit}><Crosshair size={16} /></button>
    </div>
  </>;
}
