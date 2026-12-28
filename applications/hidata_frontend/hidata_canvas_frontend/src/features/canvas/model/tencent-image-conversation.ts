/** Server-owned conversation continuation. No client history/session or inherited task. */
export const TENCENT_IMAGE_CONVERSATION_MODEL = "hy-image-3-5-preview";

type Source = {
  type: string;
  status: string;
  taskId?: string;
  outputUrl?: string;
  config: Record<string, any>;
};
type Model = {
  code: string;
  model_type: string;
  provider?: { code: string } | null;
};
export const canContinueTencentImage = (
  node: Source,
  models: readonly Model[],
  mock = false,
) => {
  const taskId = String(node.taskId || "").trim();
  return (
    node.type === "image" &&
    node.status === "succeeded" &&
    Boolean(node.outputUrl) &&
    taskId.length > 0 &&
    taskId.length <= 64 &&
    (mock || !/^(mock|demo|preview)[-_]/i.test(taskId)) &&
    node.config.model === TENCENT_IMAGE_CONVERSATION_MODEL &&
    models.some(
      (model) =>
        model.code === TENCENT_IMAGE_CONVERSATION_MODEL &&
        model.model_type === "image" &&
        model.provider?.code === "tencent_tokenhub",
    )
  );
};
export const tencentImageContinuationConfig = (node: Source) => ({
  model: TENCENT_IMAGE_CONVERSATION_MODEL,
  ratio: node.config.ratio || "1:1",
  resolution: node.config.resolution || "2k",
  params: { parent_task_id: String(node.taskId || "").trim() },
});
