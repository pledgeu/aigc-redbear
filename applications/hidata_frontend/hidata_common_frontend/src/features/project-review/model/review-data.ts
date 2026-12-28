export type ReviewUser = {
  id: number;
  account: string;
  username: string;
  status: number;
};
export type ReviewProject = {
  id: string | number;
  kind: string;
  title?: string;
  name?: string;
  preview_url?: string;
  updatedAt?: string;
  update_time?: string;
};
export type ReviewDetail = Record<string, unknown> & {
  title?: string;
  name?: string;
  assets?: unknown[];
  tasks?: unknown[];
  workspace?: unknown;
};
export type ReviewCategory = "canvas";
export function reviewMediaUrl(value: unknown): string {
  if (typeof value !== "string") return "";
  if (
    /^https?:\/\//i.test(value) ||
    (/^\//.test(value) && !/^\/\//.test(value))
  )
    return value;
  return "";
}
