export type Language = "python" | "javascript";
export type UseCase = "image" | "audio" | "video";

export const examples = {
  image: {
    name: "文生图",
    task: "text_to_image",
    prompt: "在海边的长椅上放一束鲜花，清晨自然光。",
  },
  audio: {
    name: "语音合成",
    task: "text_to_audio",
    prompt: "欢迎来到 HiSpeed 的声音工作室。",
  },
  video: {
    name: "图生视频",
    task: "image_to_video",
    prompt: "以参考画面为起点，镜头向前缓慢推进。",
  },
};

export function generationExample(language: Language, scenario: UseCase) {
  const prompt = JSON.stringify(examples[scenario].prompt);
  if (language === "python")
    return [
      "import os",
      "from hidata import Client",
      "",
      'with Client(api_key=os.environ["HIDATA_API_KEY"], base_url=os.environ["HIDATA_BASE_URL"]) as client:',
      '    model = os.environ["HIDATA_MODEL"]',
      "    prompt = " + prompt,
      ...(scenario === "video"
        ? [
            '    rules = client.get_model(model)["file_inputs"]["roles"]',
            '    role = next(r["role"] for r in rules if r["role"] in {"first_frame", "reference_image"})',
            '    frame = client.upload_file(os.environ["HIDATA_INPUT_FILE"])',
            '    options = {"input_files": [{"file_id": frame["file_id"], "role": role}]}',
          ]
        : ["    options = {}"]),
      "    quote = client.quote(model, prompt, **options)",
      '    task = client.generate(model, prompt, **options, max_points=quote["quoted_points"],',
      '                           idempotency_key=os.environ["HIDATA_REQUEST_KEY"])',
      '    print(task["task_id"], flush=True)',
      "    task = client.wait(task, timeout=300, poll_interval=2)",
      '    if task["status"] != "succeeded": raise RuntimeError(task.get("error") or task["status"])',
      '    if not task.get("outputs"): raise RuntimeError("任务未返回文件")',
      '    client.download_output(task["outputs"][0], os.environ["HIDATA_OUTPUT_FILE"])',
    ].join("\n");
  return [
    'import { HiDataClient } from "@hidata/sdk";',
    "",
    "const env = process.env;",
    "const client = new HiDataClient({ apiKey: env.HIDATA_API_KEY, baseUrl: env.HIDATA_BASE_URL });",
    "const input = { model: env.HIDATA_MODEL, prompt: " + prompt + " };",
    ...(scenario === "video"
      ? [
          "const model = await client.getModel(input.model);",
          'const role = model.file_inputs.roles.find(r => ["first_frame","reference_image"].includes(r.role));',
          'if (!role) throw new Error("请选择支持图片素材的图生视频模型");',
          "const frame = await client.uploadFile(env.HIDATA_INPUT_FILE);",
          "input.input_files = [{ file_id: frame.file_id, role: role.role }];",
        ]
      : []),
    "const quote = await client.quote(input);",
    "const task = await client.generate({ ...input, max_points: quote.quoted_points },",
    "                                   { idempotencyKey: env.HIDATA_REQUEST_KEY });",
    "console.log(task.task_id);",
    "const result = await client.wait(task, { timeoutMs: 300000, pollIntervalMs: 2000 });",
    'if (result.status !== "succeeded") throw new Error(result.error?.message || result.status);',
    'if (!result.outputs?.length) throw new Error("任务未返回文件");',
    "await client.downloadOutput(result.outputs[0], env.HIDATA_OUTPUT_FILE);",
  ].join("\n");
}

export function signatureExample(language: Language) {
  if (language === "python")
    return [
      "# python verify.py headers.json body.bin",
      "import json, os, sys",
      "from pathlib import Path",
      "from hidata import verify_webhook",
      "",
      'headers = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))',
      "raw_body = Path(sys.argv[2]).read_bytes()",
      'event = verify_webhook(raw_body, headers, os.environ["HIDATA_WEBHOOK_SECRET"])',
      'print(event["event_id"], event["type"], event["data"]["task_id"])',
    ].join("\n");
  return [
    "// node verify.mjs headers.json body.bin",
    'import { readFile } from "node:fs/promises";',
    'import { verifyWebhook } from "@hidata/sdk";',
    "",
    'const headers = JSON.parse(await readFile(process.argv[2], "utf8"));',
    "const rawBody = await readFile(process.argv[3]);",
    "const event = verifyWebhook(rawBody, headers, process.env.HIDATA_WEBHOOK_SECRET);",
    "console.log(event.event_id, event.type, event.data.task_id);",
  ].join("\n");
}
