import { isShowcaseProject, requireShowcaseProject } from "@hidata/frontend-sdk/showcase";
import { adminFetch } from "../../../services/adminAuth";
import { unwrap } from "../../../api/admin";
import { resolveFrontendEnvironment } from "@hidata/frontend-sdk/environment";
const environment = resolveFrontendEnvironment(
  import.meta.env,
  import.meta.env.MODE,
);
export type ShowcaseRow = {
  public_id: string;
  title: string;
  project_type: string;
  status: string;
  is_featured: boolean;
  review_note?: string;
  publication_stage?: string;
  snapshot_version?: number;
  submission_key?: string;
  recipient_user_ids?: number[];
  share_scope?: string;
  destination?: "square" | "library" | "users";
  library_name?: string;
  author: { username?: string; id: number };
};
export type ModerationAction =
  "approve" | "reject" | "offline" | "feature" | "unfeature";
const mockRows: ShowcaseRow[] = [
  {
    public_id: "00000000-0000-4000-8000-000000000001",
    title: "本地待审核作品",
    project_type: "canvas",
    status: "pending",
    is_featured: false,
    publication_stage: "ready",
    author: { id: 1, username: "演示用户" },
  },
];
export async function listReviewProjects(status: string, offset: number) {
  if (environment.mockEnabled) {
    const rows = mockRows.filter((row) => !status || row.status === status);
    return {
      items: rows.slice(offset, offset + 20),
      total: rows.length,
      offset,
      limit: 20,
    };
  }
  return unwrap<{
    items: ShowcaseRow[];
    total: number;
    offset: number;
    limit: number;
  }>(
    await adminFetch(
      `/api/showcase/admin/projects?offset=${offset}&limit=20${status ? `&status=${encodeURIComponent(status)}` : ""}`,
    ),
    "审核列表读取失败",
  ).then((page) => ({ ...page, items: page.items.filter(isShowcaseProject) }));
}
export async function moderateProject(
  id: string,
  action: ModerationAction,
  note: string,
  destination?: "square" | "library" | "users",
  libraryName?: string,
  snapshotVersion?: number,
  recipientUserIds?: number[],
  submissionKey?: string,
) {
  if (environment.mockEnabled) {
    const row = mockRows.find((row) => row.public_id === id);
    if (!row) throw Error("作品不存在");
    if (action === "approve") row.status = "published";
    if (action === "reject") row.status = "rejected";
    if (action === "offline") row.status = "offline";
    if (action === "feature" || action === "unfeature")
      row.is_featured = action === "feature";
    row.review_note = note;
    if (action === "approve") {
      row.destination = destination;
      row.recipient_user_ids = recipientUserIds;
      row.library_name = libraryName;
    }
    return { ...row };
  }
  return unwrap<ShowcaseRow>(
    await adminFetch(
      `/api/showcase/admin/projects/${encodeURIComponent(id)}/moderate`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          action,
          snapshot_version: snapshotVersion,
          submission_key: submissionKey,
          review_note: note || null,
          ...(action === "approve"
            ? { destination, library_name: libraryName || null, recipient_user_ids: recipientUserIds }
            : {}),
        }),
      },
    ),
    "审核操作失败",
  );
}

export type ReviewReplay = {
  project_type: string;
  readonly: true;
  snapshot_version: number;
  snapshot_payload: Record<string, unknown>;
  resources: Array<{
    logical_key: string;
    resource_role: string;
    media_type?: string | null;
    access_url: string;
  }>;
};
export async function fetchReviewReplay(id: string) {
  if (environment.mockEnabled)
    return {
      project_type: "canvas",
      readonly: true as const,
      snapshot_version: 1,
      snapshot_payload: { title: "演示审核快照" },
      resources: [],
    };
  return unwrap<ReviewReplay>(
    await adminFetch(
      `/api/showcase/admin/projects/${encodeURIComponent(id)}/replay`,
    ),
    "审核快照读取失败",
  ).then(requireShowcaseProject);
}
