<template>
  <section
    class="dev-card dev-panel dev-gap-bottom"
    aria-label="三项配置快速接入"
  >
    <div class="dev-panel-heading">
      <h2>用 HiSpeed Key、URL 和模型名开始调用</h2>
      <RouterLink :to="go('developer-keys')">管理密钥 <Right /></RouterLink>
    </div>
    <p>
      选择下方模型，复制接入配置，在自己的服务端运行示例。任务与文件按应用隔离。
    </p>
    <ol class="dev-connect-steps">
      <li>创建应用并签发 HiSpeed API Key，立即保存一次性完整密钥。</li>
      <li>复制下面的 HiSpeed Base URL 和公开模型名，设置服务端环境变量。</li>
      <li>先检查鉴权，再运行完整示例，保存任务 ID 并下载结果。</li>
    </ol>
    <p class="dev-caption">
      按接入平台选择协议，复制对应的 URL 和模型名。Updream 等图片客户端可选择
      OpenAI
      文生图，自建服务可使用原生异步接口。可选协议取决于当前应用的模型目录。
    </p>
    <div class="dev-connect-fields">
      <label class="dev-protocol-select"
        >接入协议<select v-model="protocol" aria-label="选择接入协议">
          <option value="native">HiSpeed 原生异步</option>
          <option v-if="hasProtocol('openai_images')" value="openai_images">OpenAI 文生图</option>
          <option
            v-if="hasProtocol('openai_image_edits')"
            value="openai_image_edits"
          >
            OpenAI 图像编辑
          </option>
          <option v-if="hasProtocol('openai_chat')" value="openai_chat">
            OpenAI 聊天与流式输出
          </option>
          <option v-if="hasProtocol('wavespeed')" value="wavespeed">
            WaveSpeed SDK
          </option>
        </select></label
      >
      <label
        >Base URL<input
          readonly
          :value="base"
          aria-label="接入 Base URL" /></label
      ><button class="dev-action" @click="copy(base)">复制 URL</button>
      <label
        >HiSpeed API Key<input
          readonly
          value="使用当前应用签发的 hd_live_… 完整密钥"
          aria-label="API Key 使用说明" /></label
      ><RouterLink class="dev-action" :to="go('developer-keys')"
        >获取 Key</RouterLink
      >
      <label
        >模型名称<select
          v-if="models.length"
          :value="model?.id"
          aria-label="选择接入模型"
          @change="selectedId = ($event.target as HTMLSelectElement).value"
        >
          <option v-for="item in models" :key="item.id" :value="item.id">
            {{ mediaLabels[item.modality] || item.modality }} ·
            {{ connectionName(item.id) }}
          </option></select
        ><input v-else readonly value="暂无可调用模型" /></label
      ><button
        class="dev-action"
        :disabled="!model"
        @click="model && copy(connectionName(model.id))"
      >
        复制模型名
      </button>
    </div>
    <p v-if="catalog.loading.value" class="dev-empty">正在加载可用模型…</p>
    <p v-else-if="catalog.error.value" class="dev-alert" role="alert">
      {{ catalog.error.value }}
      <button @click="catalog.refresh">重试模型目录</button>
    </p>
    <p v-else-if="!model" class="dev-empty">
      当前目录没有声明支持所选协议的模型。请确认服务端版本，并在模型接入与发布后台核对模型能力。
    </p>
    <RouterLink
      v-if="compact"
      class="dev-action dev-gap"
      :to="{ ...go('developer-docs'), hash: '#quickstart' }"
      >查看完整调用示例 <Right
    /></RouterLink>
    <template v-if="model && !compact && protocol === 'native'">
      <div class="dev-panel-heading dev-gap">
        <h3>1. 配置调用环境</h3>
        <button class="dev-link" @click="copy(environment)">
          复制环境配置
        </button>
      </div>
      <p>
        以下命令适用于 Bash / zsh。将 Key
        占位值替换为完整密钥；每个新业务请求使用新的请求键。密钥不应进入前端代码、公开仓库或分享截图。
      </p>
      <pre tabindex="0" data-connect="environment">{{ environment }}</pre>
      <div class="dev-panel-heading dev-gap">
        <h3>2. 检查鉴权和模型权限</h3>
        <button class="dev-link" @click="copy(check)">复制检查命令</button>
      </div>
      <p>
        此请求仅查询模型目录，不发起生成、不扣生成积分。返回
        <code>items</code> 后，确认其中包含 <code>{{ model.id }}</code
        >。
      </p>
      <pre tabindex="0" data-connect="check">{{ check }}</pre>
      <h3 class="dev-gap">3. 提交、查询并下载</h3>
      <p>
        当前模型 <code>{{ model.id }}</code> ·
        {{
          taskLabels[model.task_type] || model.task_type
        }}。示例使用该模型已发布的默认参数，先报价，再按报价设置积分上限。
      </p>
      <p v-if="roles.length">
        此模型需要
        {{ roles.length }}
        份素材。先将环境变量中的路径改成实际本地文件路径，示例会上传素材并使用返回的
        file_id。角色为 {{ roles.join("、") }}。
      </p>
      <p v-if="model.modality === 'audio'">
        音色、编码和采样率以模型默认参数为准。音乐模型的时长可为目标参数，实际时长以生成结果为准。一次任务可能返回多条音轨，示例会下载
        outputs 中的全部结果。
      </p>
      <RouterLink
        :to="go('developer-model', { modelId: model.id }, { tab: 'api' })"
        >打开模型参数与在线试用 <Right
      /></RouterLink>
      <CodeExample :model="model" :input="input!" />
      <h3 class="dev-gap">连接中断后恢复原请求</h3>
      <p>
        示例会在提交前将含素材 ID 和积分上限的完整请求保存到
        HIDATA_REQUEST_FILE。保留原请求键和该文件；若已存在文件，首次调用脚本会停止，避免覆盖恢复数据。下面的命令仅重发已保存请求，不会重新上传素材或重新报价。确认新业务请求时，再生成新的请求键与文件名。
      </p>
      <pre tabindex="0">{{ recovery }}</pre>
      <p>
        拿到 task_id
        后，可查询原任务。示例默认最多等待约十五分钟，并有单次网络请求时限。等待结束不会取消服务端任务。
      </p>
      <pre tabindex="0">{{ lookup }}</pre>
      <p class="dev-caption">
        受理返回 queued/running 时任务仍在执行，只有 succeeded
        才可读取结果。客户端超时不代表任务失败。重试提交必须保留相同的请求键、请求体、素材
        ID 和预算，避免重复任务。文件下载仍需携带同应用的有效
        Key；不要直接把鉴权下载地址作为公开图片链接。
      </p>
    </template>
    <template v-if="model && !compact && protocol !== 'native'">
      <p class="dev-gap">
        {{
          protocol.startsWith("openai_")
            ? "示例使用官方 OpenAI Python SDK。默认只传模型名和提示词，可选字段按模型能力设置。"
            : "示例使用官方 WaveSpeed Python SDK。SDK 会追加 /api/v3，Base URL 请使用上方完整值。"
        }}
      </p>
      <p v-if="roles.length">
        此模型需要素材，请先通过上传接口或 SDK 上传，并按模型参数提供对应素材。
      </p>
      <p v-if="protocol === 'openai_image_edits'">
        将 HIDATA_IMAGE_PATH 环境变量设置为本地 PNG、JPEG 或 WebP
        路径。蒙版仅适用于目录明确支持该素材角色的模型。
      </p>
      <pre
        v-if="!roles.length || protocol === 'openai_image_edits'"
        tabindex="0"
        >{{ protocolExample }}</pre>
      <p class="dev-caption">
        密钥通过环境变量读取。连接中断后保留原任务 ID 续查。OpenAI
        客户端请设置覆盖模型生成时间的请求超时。
        <template v-if="protocol === 'wavespeed'">
          WaveSpeed SDK 默认异步提交并查询结果。
          <template v-if="model.protocols?.wavespeed?.defaults?.aspect_ratio">
            用独立字段设置时长、比例、分辨率和音频。报价接口为 POST /api/compat/wavespeed/v3/model/price，传入 model_id 和 input，返回预留积分。
          </template>
        </template>
      </p>
    </template>
    <p v-if="notice" class="dev-caption" role="status">{{ notice }}</p>
  </section>
</template>
<script setup lang="ts">
import { computed, ref } from "vue";
import { Right } from "@element-plus/icons-vue";
import { publicBaseUrl, type GenerationInput } from "./api";
import { hiDataApi } from "./hidata-compat";
import {
  mediaLabels,
  samplePrompt,
  taskLabels,
  starterModel,
} from "./capabilities";
import { missingFiles } from "./code-samples";
import { useWorkspace } from "./workspace";
import CodeExample from "./CodeExample.vue";
import {
  type ConnectionProtocol,
  guideModels,
  connectionBaseUrl,
  connectionModelName,
} from "./connection-protocols";
defineProps<{ compact?: boolean }>();
const { models: mediaModels, catalog, go } = useWorkspace();
const protocol = ref<ConnectionProtocol>("native");
function availableModels(name: ConnectionProtocol) {
  if (hiDataApi && name !== "native" && name !== "openai_images") return [];
  return guideModels(catalog.data.value?.items ?? [], mediaModels.value, name);
}
function hasProtocol(name: ConnectionProtocol) {
  return availableModels(name).length > 0;
}
const models = computed(() => availableModels(protocol.value));
const base = computed(() => connectionBaseUrl(publicBaseUrl(), protocol.value));
const selectedId = ref(""),
  notice = ref("");
const connectionName = (id: string) => connectionModelName(id, protocol.value);
const model = computed(
  () =>
    models.value.find((item) => item.id === selectedId.value) ||
    starterModel(models.value) ||
    models.value[0],
);
const input = computed<GenerationInput | null>(() =>
  model.value
    ? {
        model: model.value.id,
        prompt: samplePrompt(model.value, 0),
        parameters: { ...model.value.defaults },
        input_files: [],
      }
    : null,
);
const protocolExample = computed(() => {
  const id = model.value ? connectionName(model.value.id) : "";
  const prompt = model.value ? samplePrompt(model.value, 0) : "";
  if (protocol.value === "openai_chat")
    return [
      "# python -m pip install openai",
      "import os",
      "from openai import OpenAI",
      `client = OpenAI(api_key=os.environ["HIDATA_API_KEY"], base_url=${JSON.stringify(base.value)}, timeout=300, max_retries=0)`,
      '# 为每次新请求设置唯一 HIDATA_REQUEST_ID。断线恢复时使用相同值和完全相同的参数。',
      'request_id = os.environ["HIDATA_REQUEST_ID"]',
      `stream = client.chat.completions.create(model=${JSON.stringify(id)}, messages=[{"role":"user","content":"请简短介绍你自己"}], max_tokens=128, stream=True, stream_options={"include_usage":True}, extra_headers={"Idempotency-Key":request_id})`,
      "for chunk in stream:",
      '    if chunk.choices: print(chunk.choices[0].delta.content or "", end="", flush=True)',
    ].join("\n");
  if (protocol.value === "openai_image_edits")
    return [
      "# python -m pip install openai",
      "import os, uuid",
      "from openai import OpenAI",
      `client = OpenAI(api_key=os.environ["HIDATA_API_KEY"], base_url=${JSON.stringify(base.value)}, timeout=300, max_retries=0)`,
      'with open(os.environ["HIDATA_IMAGE_PATH"], "rb") as image:',
      `    result = client.images.edit(model=${JSON.stringify(id)}, image=image, prompt="将背景改为柔和的日落光线", extra_headers={"Idempotency-Key":str(uuid.uuid4())})`,
      "print(result.data[0].b64_json)",
    ].join("\n");
  if (protocol.value === "openai_images")
    return [
      "# python -m pip install openai",
      "import os, uuid",
      "from openai import OpenAI",
      `client = OpenAI(api_key=os.environ["HIDATA_API_KEY"], base_url=${JSON.stringify(base.value)}, timeout=300, max_retries=0)`,
      `result = client.images.generate(model=${JSON.stringify(id)}, prompt=${JSON.stringify(prompt)}, extra_headers={"Idempotency-Key": str(uuid.uuid4())})`,
      "print(result.data[0].b64_json)",
    ].join("\n");
  return [
    "# python -m pip install wavespeed",
    "import os, json",
    "from wavespeed import Client",
    `client = Client(api_key=os.environ["HIDATA_API_KEY"], base_url=${JSON.stringify(base.value)})`,
    `result = client.run(${JSON.stringify(id)}, json.loads(${JSON.stringify(JSON.stringify({ prompt, ...(model.value?.protocols?.wavespeed?.defaults ?? model.value?.defaults) }))}), poll_interval=2.0)`,
    "print(result)",
  ].join("\n");
});
const roles = computed(() =>
  model.value && input.value ? missingFiles(model.value, input.value) : [],
);
const shell = (value: string) => "'" + value.replaceAll("'", "'\"'\"'") + "'";
const environment = computed(() =>
  [
    "export HIDATA_API_KEY='替换为你的完整 HiSpeed API Key'",
    "export HIDATA_BASE_URL=" + shell(base.value),
    "export HIDATA_MODEL=" + shell(model.value?.id || ""),
    'export HIDATA_REQUEST_KEY="$(uuidgen)"',
    'export HIDATA_REQUEST_FILE="./hidata-request-$HIDATA_REQUEST_KEY.json"',
    "export HIDATA_OUTPUT_FILE=" +
      shell(
        "./hidata-result." +
          (model.value?.modality === "video"
            ? "mp4"
            : model.value?.modality === "audio"
              ? String(model.value.defaults.output_format || "mp3")
              : "png"),
      ),
    ...roles.value.map(
      (role, index) =>
        `export HIDATA_INPUT_FILE_${index + 1}=${shell("./" + role + "-" + (index + 1) + ".png")}`,
    ),
  ].join("\n"),
);
const recovery =
  'curl --fail-with-body --connect-timeout 10 --max-time 60 "$HIDATA_BASE_URL/generations" \\\n  -H "Authorization: Bearer $HIDATA_API_KEY" \\\n  -H "Idempotency-Key: $HIDATA_REQUEST_KEY" \\\n  -H "Content-Type: application/json" \\\n  --data-binary "@$HIDATA_REQUEST_FILE"';
const lookup =
  'export HIDATA_TASK_ID="替换为原任务的 task_id"\ncurl --fail-with-body --connect-timeout 10 --max-time 30 "$HIDATA_BASE_URL/generations/$HIDATA_TASK_ID" \\\n  -H "Authorization: Bearer $HIDATA_API_KEY"';
const check =
  'curl --fail-with-body --connect-timeout 10 --max-time 30 "$HIDATA_BASE_URL/models" \\\n  -H "Authorization: Bearer $HIDATA_API_KEY"';
async function copy(value: string) {
  try {
    await navigator.clipboard.writeText(value);
    notice.value = "已复制，请在自己的服务端配置和运行。";
  } catch {
    notice.value = "复制失败，请选中文本手动复制。";
  }
}
</script>
