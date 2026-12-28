import { mockEnabled } from "@/shared/config/runtime";
export function reviewMock(path: string): unknown {
  if (!mockEnabled) throw new Error("当前环境禁止审阅 Mock");
  const url = new URL(path, window.location.origin);
  const users = [
    { id: 901, username: "演示创作者", account: "demo-creator", status: 1 },
    { id: 902, username: "演示团队", account: "demo-team", status: 1 },
  ];
  if (url.pathname === "/api/project-review/users") {
    const query = url.searchParams.get("search") || "";
    const items = users.filter((user) =>
      `${user.username} ${user.account}`.includes(query),
    );
    return {
      items: Number(url.searchParams.get("page") || 1) === 1 ? items : [],
      total: items.length,
    };
  }
  const owner = Number(url.pathname.match(/users\/(\d+)/)?.[1]);
  const user = users.find((item) => item.id === owner);
  if (!user) throw new Error("演示用户不存在");
  if (!url.pathname.includes("/projects/")) return user;
  const category = url.pathname.split("/").at(-1);
  const id = `${category}-${owner}`;
  const project = {
    id,
    kind: category,
    title: "本地演示 · 画布项目",
    updatedAt: "2026-10-14",
  };
  if (!url.searchParams.has("project_id"))
    return {
      items: Number(url.searchParams.get("offset") || 0) === 0 ? [project] : [],
      total: 1,
    };
  if (url.searchParams.get("project_id") !== id)
    throw new Error("演示项目不属于所选用户");
  return {
    ...project,
    assets: [
      {
        name: "演示素材",
        prompt: "本地 Mock 内容，不对应任何真实用户项目",
        mediaType: "text",
      },
    ],
    tasks: [
      {
        id: "demo-task",
        status: "succeeded",
        prompt: "仅用于验证只读展开、文本复制和分页状态",
        params: { ratio: "9:16", model: "Mock" },
      },
    ],
  };
}
