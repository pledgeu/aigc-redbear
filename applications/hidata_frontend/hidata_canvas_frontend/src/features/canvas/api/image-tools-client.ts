export type ImageTool =
  | "upscale-crisp"
  | "edit-qwen"
  | "erase"
  | "outpaint"
  | "remove-background"
  | "layered";
export type ImageToolOptions = {
  tool: ImageTool;
  imageBlob: Blob;
  maskBlob?: Blob;
  prompt?: string;
  size?: string;
};
export type ImageToolResult = {
  blob: Blob;
  model: string;
  elapsedMs: number;
  mock?: boolean;
};
