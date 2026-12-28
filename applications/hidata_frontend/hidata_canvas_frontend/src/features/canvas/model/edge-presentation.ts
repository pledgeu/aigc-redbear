import { computed } from "vue";
import type { ComputedRef, Ref } from "vue";
import type {
  CanvasEdge,
  CanvasNode,
} from "../../../entities/canvas/model/types";

type Point = { x: number; y: number };
type Geometry = {
  a: Point;
  b: Point;
  path: string;
  minX: number;
  maxX: number;
  minY: number;
  maxY: number;
};

type Bounds = Pick<Geometry, "minX" | "minY" | "maxX" | "maxY">;
const midpoint = (a: Point, b: Point) => ({ x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 });
const inside = (point: Point, view: Bounds) =>
  point.x >= view.minX && point.x <= view.maxX && point.y >= view.minY && point.y <= view.maxY;

// A diagonal link can have a huge bounding box without crossing the screen.
// Subdivide only ambiguous cubics. Keep uncertain segments at the depth limit
// so the line and its transparent hit area can never disappear mid-gesture.
function intersects(a: Point, b: Point, c: Point, d: Point, view: Bounds, depth: number): boolean {
  if (Math.max(a.x, b.x, c.x, d.x) < view.minX || Math.min(a.x, b.x, c.x, d.x) > view.maxX ||
      Math.max(a.y, b.y, c.y, d.y) < view.minY || Math.min(a.y, b.y, c.y, d.y) > view.maxY) return false;
  if (!depth || inside(a, view) || inside(d, view)) return true;
  const ab = midpoint(a, b), bc = midpoint(b, c), cd = midpoint(c, d);
  const left = midpoint(ab, bc), right = midpoint(bc, cd), mid = midpoint(left, right);
  return intersects(a, ab, left, mid, view, depth - 1) || intersects(mid, right, cd, d, view, depth - 1);
}

export const createCanvasEdgePresentation = (options: {
  nodes: Ref<CanvasNode[]>;
  edges: Ref<CanvasEdge[]>;
  zoom: Ref<number>;
  panX: Ref<number>;
  panY: Ref<number>;
  size: Ref<{ width: number; height: number }>;
  port: (node: CanvasNode, side: "left" | "right") => Point;
}) => {
  const nodesById = computed(
    () => new Map(options.nodes.value.map((node) => [node.id, node])),
  );
  const cache = new Map<CanvasEdge, ComputedRef<Geometry | null>>();
  const geometries = computed(() => {
    const current = new Set(options.edges.value);
    for (const edge of cache.keys()) if (!current.has(edge)) cache.delete(edge);
    return options.edges.value.map((edge) => {
      if (!cache.has(edge))
        cache.set(
          edge,
          computed(() => {
            const source = nodesById.value.get(edge.source),
              target = nodesById.value.get(edge.target);
            if (!source || !target || source.data?.hiddenFromCanvas || target.data?.hiddenFromCanvas) return null;
            const a = options.port(source, "right"),
              b = options.port(target, "left");
            // The cubic is contained in its control-point hull, including curves
            // whose two endpoints are both outside the viewport.
            return {
              a, b,
              path: `M ${a.x} ${a.y} C ${a.x + 82} ${a.y}, ${b.x - 82} ${b.y}, ${b.x} ${b.y}`,
              minX: Math.min(a.x, b.x - 82),
              maxX: Math.max(a.x + 82, b.x),
              minY: Math.min(a.y, b.y),
              maxY: Math.max(a.y, b.y),
            };
          }),
        );
      return { edge, geometry: cache.get(edge)! };
    });
  });
  const visibleEdges = computed<{ edge: CanvasEdge; path: string }[]>((previous) => {
    const scale = Math.max(0.01, options.zoom.value),
      margin = Math.max(24, 80 / scale);
    const minX = -options.panX.value / scale - margin,
      minY = -options.panY.value / scale - margin;
    const maxX =
      (options.size.value.width - options.panX.value) / scale + margin;
    const maxY =
      (options.size.value.height - options.panY.value) / scale + margin;
    const view = { minX, maxX, minY, maxY };
    const measured = options.size.value.width > 1 && options.size.value.height > 1;
    const visible: { edge: CanvasEdge; path: string }[] = [];
    let unchanged = true;
    for (const { edge, geometry } of geometries.value) {
      const value = geometry.value;
      if (!value) continue;
      if (measured) {
        if (value.maxX < minX || value.minX > maxX || value.maxY < minY || value.minY > maxY) continue;
        const { a, b } = value;
        if (!inside(a, view) && !inside(b, view) &&
            !intersects(a, { x: a.x + 82, y: a.y }, { x: b.x - 82, y: b.y }, b, view, 5)) continue;
      }
      const old = previous?.[visible.length];
      if (old?.edge === edge && old.path === value.path) visible.push(old);
      else {
        unchanged = false;
        visible.push({ edge, path: value.path });
      }
    }
    return unchanged && previous?.length === visible.length ? previous : visible;
  });
  return { visibleEdges };
};
