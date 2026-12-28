import type { GenerationInput, Model } from "./api";

// Complete the example with local files only for slots the user has not
// already filled. Uploaded IDs from the Playground belong to the same app.
export function missingFiles(model: Model, input: GenerationInput) {
  const rules = model.file_inputs;
  if (!rules) return [];
  const used = [...(input.input_files || []).map((f) => f.role)];
  const missing: string[] = [];
  function add(role: string) {
    missing.push(role);
    used.push(role);
  }
  for (const entry of rules.roles)
    if (entry.required && !used.includes(entry.role)) add(entry.role);
  while (used.length < rules.min_files) {
    const choice = rules.roles.find(
      (r) => used.filter((role) => role === r.role).length < r.max_count,
    );
    if (!choice) break;
    add(choice.role);
  }
  return missing;
}

export function sampleCode(
  language: string,
  base: string,
  model: Model,
  input: GenerationInput,
) {
  const body = JSON.stringify(input, null, 2);
  if (language === "json") return body;
  if (language === "schema")
    return JSON.stringify(
      {
        model: model.id,
        task_type: model.task_type,
        modality: model.modality,
        parameters: model.parameters,
        defaults: model.defaults,
        file_inputs: model.file_inputs,
      },
      null,
      2,
    );
  const roles = missingFiles(model, input);
  if (language === "python") {
    const uploads = roles.flatMap((role, i) => [
      'path = os.environ["HIDATA_INPUT_FILE_' + (i + 1) + '"]',
      'with open(path, "rb") as source:',
      '    part = (os.path.basename(path), source, mimetypes.guess_type(path)[0] or "application/octet-stream")',
      '    uploaded = requests.post(base + "/files", files={"file": part}, headers=headers, timeout=120)',
      "uploaded.raise_for_status()",
      'payload.setdefault("input_files", []).append({"role": ' +
        JSON.stringify(role) +
        ', "file_id": uploaded.json()["file_id"]})',
    ]);
    return [
      "import json, mimetypes, os, time, uuid, requests",
      "from urllib.parse import urljoin",
      'base = (os.environ.get("HIDATA_BASE_URL") or ' +
        JSON.stringify(base) +
        ').rstrip("/")',
      'headers = {"Authorization": "Bearer " + os.environ["HIDATA_API_KEY"]}',
      'key = os.environ.get("HIDATA_REQUEST_KEY") or str(uuid.uuid4())',
      'print("Idempotency-Key:", key, flush=True)',
      "payload = json.loads(" + JSON.stringify(body) + ")",
      'payload["model"] = os.environ.get("HIDATA_MODEL") or payload["model"]',
      ...uploads,
      'quote = requests.post(base + "/quotes", json=payload, headers=headers, timeout=30)',
      "quote.raise_for_status()",
      'payload["max_points"] = quote.json()["quoted_points"]',
      'if os.environ.get("HIDATA_REQUEST_FILE"):',
      '    with open(os.environ["HIDATA_REQUEST_FILE"], "x", encoding="utf-8") as saved: json.dump(payload, saved, ensure_ascii=False)',
      'res = requests.post(base + "/generations", json=payload, headers={**headers, "Idempotency-Key": key}, timeout=30)',
      "res.raise_for_status()",
      "task = res.json()",
      'print("task_id:", task["task_id"], flush=True)',
      'deadline = time.monotonic() + float(os.environ.get("HIDATA_WAIT_SECONDS", "900"))',
      'while task["status"] in {"queued", "running"}:',
      '    if time.monotonic() >= deadline: raise TimeoutError("等待超时，任务仍可查询: " + task["task_id"])',
      "    time.sleep(3)",
      '    res = requests.get(urljoin(base, task["status_url"]), headers=headers, timeout=30)',
      "    if res.status_code == 429:",
      '        time.sleep(int(res.headers.get("Retry-After") or 3))',
      "        continue",
      "    res.raise_for_status()",
      "    task = res.json()",
      "print(task)",
      'if task["status"] != "succeeded": raise SystemExit(1)',
      'if os.environ.get("HIDATA_OUTPUT_FILE") and task["outputs"]:',
      '    with requests.get(urljoin(base, task["outputs"][0]["url"]), headers=headers, stream=True, timeout=120) as content:',
      "        content.raise_for_status()",
      '        with open(os.environ["HIDATA_OUTPUT_FILE"], "wb") as out:',
      "            for chunk in content.iter_content(65536): out.write(chunk)",
    ].join("\n");
  }
  if (language === "js") {
    const uploads = roles.flatMap((role, i) => [
      "{",
      "  const path = process.env.HIDATA_INPUT_FILE_" + (i + 1) + ";",
      "  const form = new FormData();",
      '  form.append("file", await openAsBlob(path, { type: types[extname(path).toLowerCase()] || "application/octet-stream" }), basename(path));',
      '  const uploaded = await read(await fetch(base + "/files", { method: "POST", headers, body: form, signal: AbortSignal.timeout(120000), redirect: "error" }));',
      "  (input.input_files ??= []).push({ file_id: uploaded.file_id, role: " +
        JSON.stringify(role) +
        " });",
      "}",
    ]);
    return [
      'import { randomUUID } from "node:crypto";',
      'import { createWriteStream, writeFileSync } from "node:fs";',
      'import { pipeline } from "node:stream/promises";',
      ...(roles.length
        ? [
            'import { openAsBlob } from "node:fs";',
            'import { basename, extname } from "node:path";',
            'const types = { ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp", ".gif": "image/gif", ".m4a": "audio/mp4", ".ogg": "audio/ogg", ".webm": "video/webm", ".mov": "video/quicktime", ".mp3": "audio/mpeg", ".wav": "audio/wav", ".mp4": "video/mp4" };',
          ]
        : []),
      "const base = (process.env.HIDATA_BASE_URL || " +
        JSON.stringify(base) +
        ').replace(/\\/$/, "");',
      'const headers = { Authorization: "Bearer " + process.env.HIDATA_API_KEY };',
      "const key = process.env.HIDATA_REQUEST_KEY || randomUUID();",
      'console.log("Idempotency-Key:", key);',
      "const input = " + body + ";",
      "input.model = process.env.HIDATA_MODEL || input.model;",
      "async function read(res) { if (!res.ok) throw new Error(await res.text()); return res.json(); }",
      'const json = { ...headers, "Content-Type": "application/json" };',
      ...uploads,
      'const quote = await read(await fetch(base + "/quotes", { method: "POST", headers: json, body: JSON.stringify(input), signal: AbortSignal.timeout(30000), redirect: "error" }));',
      "input.max_points = quote.quoted_points;",
      'if (process.env.HIDATA_REQUEST_FILE) writeFileSync(process.env.HIDATA_REQUEST_FILE, JSON.stringify(input), { flag: "wx", mode: 0o600 });',
      'let task = await read(await fetch(base + "/generations", { method: "POST", headers: { ...json, "Idempotency-Key": key }, body: JSON.stringify(input), signal: AbortSignal.timeout(30000), redirect: "error" }));',
      'console.log("task_id:", task.task_id);',
      "const deadline = Date.now() + Number(process.env.HIDATA_WAIT_SECONDS || 900) * 1000;",
      'while (["queued", "running"].includes(task.status)) {',
      '  if (Date.now() >= deadline) throw new Error("等待超时，任务仍可查询: " + task.task_id);',
      "  await new Promise(resolve => setTimeout(resolve, 3000));",
      '  const status = await fetch(new URL(task.status_url, base), { headers, signal: AbortSignal.timeout(30000), redirect: "error" });',
      "  if (status.status === 429) {",
      '    await new Promise(resolve => setTimeout(resolve, Number(status.headers.get("Retry-After") || 3) * 1000));',
      "    continue;",
      "  }",
      "  task = await read(status);",
      "}",
      "console.log(task);",
      'if (task.status !== "succeeded") process.exit(1);',
      "if (process.env.HIDATA_OUTPUT_FILE && task.outputs.length) {",
      '  const content = await fetch(new URL(task.outputs[0].url, base), { headers, signal: AbortSignal.timeout(30000), redirect: "error" });',
      "  if (!content.ok) throw new Error(await content.text());",
      "  await pipeline(content.body, createWriteStream(process.env.HIDATA_OUTPUT_FILE));",
      "}",
    ].join("\n");
  }
  let delimiter = "HIDATA_JSON";
  while (body.split("\n").includes(delimiter)) delimiter += "_END";
  const uploads = roles.flatMap((role, i) => [
    'FILE_ID=$(curl --connect-timeout 10 --max-time 180 --silent --show-error --fail-with-body "$BASE_URL/files" -H "$AUTH" -F "file=@${HIDATA_INPUT_FILE_' +
      (i + 1) +
      '}" | jq -er .file_id)',
    'PAYLOAD=$(jq --argjson id "$FILE_ID" --arg role \'' +
      role.replaceAll("'", "'\"'\"'") +
      "' '.input_files = ((.input_files // []) + [{file_id: $id, role: $role}])' <<< \"$PAYLOAD\")",
  ]);
  return [
    "# Bash，需 curl、jq 和 uuidgen",
    "set -euo pipefail",
    'BASE_URL="${HIDATA_BASE_URL:-' + base + '}"',
    'AUTH="Authorization: Bearer $HIDATA_API_KEY"',
    'IDEMPOTENCY_KEY="${HIDATA_REQUEST_KEY:-$(uuidgen)}"',
    'echo "Idempotency-Key: $IDEMPOTENCY_KEY"',
    "PAYLOAD=$(cat <<'" + delimiter + "'",
    body,
    delimiter,
    ")",
    'PAYLOAD=$(jq --arg model "${HIDATA_MODEL:-}" \'if $model == "" then . else .model = $model end\' <<< "$PAYLOAD")',
    ...uploads,
    'POINTS=$(curl --connect-timeout 10 --max-time 180 --silent --show-error --fail-with-body "$BASE_URL/quotes" -H "$AUTH" -H "Content-Type: application/json" --data-binary "$PAYLOAD" | jq -er .quoted_points)',
    'PAYLOAD=$(jq --argjson points "$POINTS" \'.max_points = $points\' <<< "$PAYLOAD")',
    'if [[ -n "${HIDATA_REQUEST_FILE:-}" ]]; then (umask 077; set -o noclobber; printf "%s" "$PAYLOAD" > "$HIDATA_REQUEST_FILE"); fi',
    'TASK=$(curl --connect-timeout 10 --max-time 180 --silent --show-error --fail-with-body "$BASE_URL/generations" -H "$AUTH" -H "Idempotency-Key: $IDEMPOTENCY_KEY" -H "Content-Type: application/json" --data-binary "$PAYLOAD")',
    'TASK_ID=$(jq -er .task_id <<< "$TASK")',
    'echo "task_id: $TASK_ID"',
    "DEADLINE=$((SECONDS + ${HIDATA_WAIT_SECONDS:-900}))",
    'while jq -e \'.status == "queued" or .status == "running"\' <<< "$TASK" >/dev/null; do',
    '  if (( SECONDS >= DEADLINE )); then echo "等待超时，请继续查询任务 $TASK_ID" >&2; exit 75; fi',
    "  sleep 3",
    '  TASK=$(curl --connect-timeout 10 --max-time 180 --silent --show-error --fail --retry 3 --retry-max-time 180 "$BASE_URL/generations/$TASK_ID" -H "$AUTH")',
    "done",
    'jq . <<< "$TASK"',
    '[[ $(jq -r .status <<< "$TASK") == succeeded ]] || exit 1',
    'if [[ -n "${HIDATA_OUTPUT_FILE:-}" ]] && OUT=$(jq -er \'.outputs[0].url // empty\' <<< "$TASK"); then',
    '  curl --connect-timeout 10 --max-time 180 --silent --show-error --fail-with-body "${BASE_URL%/api/open/v1}$OUT" -H "$AUTH" --output "$HIDATA_OUTPUT_FILE"',
    "fi",
  ].join("\n");
}
