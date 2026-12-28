export type CanvasNodeRequest = {
  id?: string;
  type?: string;
  [key: string]: unknown;
};

export type CanvasEdgeRequest = {
  id?: string;
  source?: string;
  target?: string;
  [key: string]: unknown;
};

export type CanvasRequest = {
  id?: string;
  title?: string;
  nodes?: CanvasNodeRequest[];
  edges?: CanvasEdgeRequest[];
  [key: string]: unknown;
};

export * from "./source-contracts";

export type { CanvasNodeRequest as SourceCanvasNodeRequest, CanvasEdgeRequest as SourceCanvasEdgeRequest } from "./source-contracts";
