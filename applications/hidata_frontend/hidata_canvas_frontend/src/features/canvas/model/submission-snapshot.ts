/** An uncertain submission must replay the exact accepted body, including its canvas. */
export function submissionSnapshot(
  existing: unknown,
  build: () => unknown,
  recovering: boolean,
): Record<string, unknown> {
  if (existing && typeof existing === "object" && !Array.isArray(existing))
    return JSON.parse(JSON.stringify(existing));
  if (recovering)
    throw new Error("任务提交结果未知且缺少原始请求，请先确认后台任务，不能自动重新提交");
  return JSON.parse(JSON.stringify(build()));
}
