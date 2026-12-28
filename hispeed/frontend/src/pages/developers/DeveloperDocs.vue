<template>
  <div class="dev-heading">
    <div>
      <h1>API 接入指南</h1>
      <p v-if="hiDataApi">
        HiSpeed 专注图片、视频与音频模型接入。文本模型请前往
        <a href="https://openhirouter.com">OpenHiRouter ↗</a>。
      </p>
      <p v-else>选择接入协议和模型，复制当前站点的 API 地址，在服务端使用 HiSpeed 密钥调用。</p>
    </div>
    <a
      class="dev-action"
      href="/api/open/v1/openapi.json"
      target="_blank"
      rel="noopener noreferrer"
      >OpenAPI 协议 ↗</a
    >
  </div>
  <div class="dev-doc-layout">
    <aside class="dev-doc-nav" aria-label="指南目录">
      <div
        v-for="group in sectionGroups"
        :key="group.title"
        class="dev-doc-group"
      >
        <h2>{{ group.title }}</h2>
        <a
          v-for="section in group.items"
          :key="section.id"
          :href="'#' + section.id"
          :class="{ active: activeHash === '#' + section.id }"
          @click="activeHash = '#' + section.id"
          >{{ section.name }}</a
        >
      </div>
    </aside>
    <div class="dev-doc-content">
      <div id="quickstart"><ConnectionGuide /></div>
      <section id="publish" class="dev-card dev-panel">
        <h2>模型与报价</h2>
        <p>
          从模型目录选择可用模型，使用页面提供的公开模型
          ID、参数定义和素材要求接入。
          同一模型支持的图片、视频、音频能力及参数范围以模型页面为准。
        </p>
        <p>
          生成前调用报价接口，将 <code>quoted_points</code> 作为生成请求的
          <code>max_points</code>。超过预算的请求会在受理前拒绝。
          任务完成后可在历史记录和账单中查看实际扣费积分，差额会自动退回。
        </p>
        <p>
          <code>model_version</code> 标识模型发布版本。
          已受理任务沿用提交时的模型配置与报价约束，重试请保留原任务 ID
          和幂等键。 参数 JSON
          支持对象、数组和条件约束，具体要求请查看模型页面的 Schema。
        </p>
      </section>
      <section id="protocol" class="dev-card dev-panel">
        <h2>接口与排错</h2>
        <template v-if="hiDataApi">
          <h3>WaveSpeed 兼容 HTTP 接口</h3>
          <p>
            使用当前应用的 Bearer Key，以 <code>/api/compat/wavespeed/v3</code>
            为基址。调用 <code>GET /models</code>，选择
            <code>compatibility.available</code> 为真的模型，保留完整的
            <code>model_id</code>。
          </p>
          <p>
            如需素材，调用 <code>POST /media/uploads</code> 申请直传票据并按票据完成上传。
            调用 <code>POST /model/price</code>，提交 model_id 和 input 获取积分报价。
            再向 <code>POST /{model_id}</code> 提交模型输入，使用
            <code>GET /predictions/{id}/result</code> 查询结果。
          </p>
        </template>
        <template v-else>
          <h3>批量查询与同步生成记录</h3>
          <p>
            使用当前应用的 Bearer Key。HTTP 基址为
            <code>/api/compat/wavespeed/v3</code>，支持自定义地址的 SDK 可使用
            <code>/api/compat/wavespeed</code> 并自动追加 <code>/api/v3</code>。
            模型名使用兼容目录 <code>GET /models</code> 返回的 model_id，例如
            <code>hispeed/doubao-seedance-2-5-260628</code>。请先核对
            compatibility.available。
          </p>
          <p>
            SDK 可通过 <code>POST /media/upload/binary</code> 上传 multipart
            文件（字段名 file）， 或通过
            <code>POST /media/uploads</code> 获取直传票据。 请在 15 分钟内使用
            download_url 作为本应用的输入，长期复用请保存 file_id。 生成前可用
            <code>POST /model/price</code> 按 model_id 和 input 询价，单位为积分。
          </p>
          <p>
            向 <code>POST /predictions</code> 发送
            <code>{"page":1,"page_size":20,"status":"completed"}</code>。 可按
            model、status、created_after 和 created_before 筛选，时间使用带时区的
            RFC 3339 格式。 每页最多 100 条，最多翻到第 100
            页。默认查最近三个月，使用 uuid 传入完整 GT 任务号可以查询更早记录。
          </p>
          <p>
            连续同步时改用 <code>POST /predictions/scroll</code>，首次只传
            page_size 与筛选条件。 当 data.has_more 为 true 时，将
            data.next_cursor 作为下次请求的 cursor。
            游标与当前密钥及筛选条件绑定，1 小时后失效。输出链接有效期 5 分钟，
            过期后使用原任务号请求
            <code>GET /predictions/{id}/result</code>，无需重新生成。
          </p>
          <p>
            通过
            <code
              >GET /api/open/v1/files?type=image&amp;limit=12&amp;offset=0</code
            >
            按时间倒序查看本应用上传的文件与未归档的成功结果。type 可选
            image、video、audio， limit 最大为 100，source 为 upload 或
            generation。
            网页素材库按应用隔离。上传和生成的图片、视频及音频可从素材库选择，
            也可粘贴本站同应用的素材链接。转发时请先确认接收人和内容，授权文件请勿公开分享。
          </p>
          <h3>WaveSpeed SDK 与通用 HTTP 平台</h3>
          <p>
            支持自定义 Base URL 的 WaveSpeed SDK 可使用本站
            <code>/api/compat/wavespeed</code> 作为 SDK 根地址，模型名称为
            <code>hispeed/公开模型名</code>。SDK 自动追加
            <code>/api/v3</code>。直接 HTTP 请求也可继续使用
            <code>/api/compat/wavespeed/v3</code>，按模型路径提交，按 prediction
            ID 查询结果。 开始调用区可选择协议并复制对应配置。
          </p>
          <p>
            n8n 可使用 HTTP Request 节点配置上述地址与 Bearer Key。 ComfyUI
            需要支持自定义地址的节点。平台专用节点是否允许修改
            URL，需检查节点设置。 图生图、视频和音频按目录中的 request_schema
            传参，上传票据返回的 download_url
            可直接作为输入。查询结果建议间隔至少两秒，视频可适当增大间隔。
          </p>
          <h3>OpenAI 聊天与流式输出</h3>
          <p>
            使用本站 /api/open/v1 基址和目录声明的聊天模型，调用 POST
            /chat/completions。 支持多轮文本消息、工具调用结果以及 stream=true
            的增量输出。 max_tokens 或 max_completion_tokens
            控制本次输出上限，最多 8192。 stream_options.include_usage
            可在流结束前读取用量。
          </p>
          <p>
            客户端断开后，任务继续处理并完成结算。
            若连接中断或任务状态需要核对，原任务会保留预留积分， 请保留任务 ID
            查询。等待或网络错误后重试须保留原 Idempotency-Key。
          </p>
        </template>
        <h3>OpenAI 图片客户端</h3>
        <p>
          Base URL 使用 <code>{{ publicBaseUrl() }}</code
          >，图片生成地址为 <code>POST /images/generations</code>。支持
          model、prompt、n、size、quality 和 response_format（b64_json 或
          url）。size 会按模型已发布能力映射到尺寸或分辨率与比例，
          不支持的参数在扣费前拒绝。目录返回的 items 保持原生格式，并增加 OpenAI
          的 data 模型列表。
          <template v-if="hiDataApi">
            请使用非流式调用。需要参考图时，先通过原生接口
            <code>POST /files</code> 上传文件，再调用 <code>POST /generations</code>。
          </template>
          <template v-else>
            参考图通过 POST /images/edits 上传。stream=true
            返回图片完成事件，partial_images 目前为 0。
          </template>
        </p>
        <p>
          每次新生成设置独立的 Idempotency-Key；重试保留同一值。图片完成后返回
          200 和 data，
          继续使用原生任务和积分结算。同步等待超时不取消任务：请按返回的 task_id
          或 status_url 查询； 不要更换幂等键重复提交。url
          结果是五分钟有效的下载链接，无需在客户端公开完整 Key。
        </p>
        <p>
          直接 HTTP 接入无需下载平台源码或安装 SDK。Python 示例使用
          requests（python -m pip install requests）；Node.js 示例需要 Node
          20+，以 .mjs 文件运行；cURL 示例需要
          Bash、curl、jq、uuidgen。HIDATA_OUTPUT_FILE
          的扩展名应与模型实际输出格式一致。
        </p>
        <table class="dev-table">
          <thead>
            <tr>
              <th>步骤</th>
              <th>接口</th>
              <th>结果</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td>查模型</td>
              <td>GET /models</td>
              <td>items 中为当前账户可调用的公开模型</td>
            </tr>
            <tr>
              <td>传素材</td>
              <td>POST /files</td>
              <td>multipart file → file_id，仅同应用可用</td>
            </tr>
            <tr>
              <td>报价</td>
              <td>POST /quotes</td>
              <td>quoted_points，受理时核对预算</td>
            </tr>
            <tr>
              <td>生成</td>
              <td>POST /generations</td>
              <td>HTTP 202，保存 task_id</td>
            </tr>
            <tr>
              <td>查结果</td>
              <td>GET /generations/{task_id}</td>
              <td>queued / running / succeeded / failed / cancelled</td>
            </tr>
            <tr>
              <td>下载</td>
              <td>GET outputs[].url</td>
              <td>使用同源地址和同应用 Key，返回媒体字节</td>
            </tr>
          </tbody>
        </table>
        <p>
          提交、查询路径相对于 Base URL；outputs[].url
          是站点根路径，按示例与源站拼接，不能重复添加
          /api/open/v1。Authorization: Bearer 后跟完整 HiSpeed
          Key。模型名须使用模型目录中的公开 ID。HiSpeed
          异步媒体协议需要提交后查询。<template v-if="hiDataApi">文本模型由 OpenHiRouter 提供接入。</template>
        </p>
        <ul>
          <li>401：检查完整密钥是否正确、已撤销或已轮换。</li>
          <li>402：账户积分不足，请充值后重试。</li>
          <li>403/404：检查模型权限，以及任务、素材是否属于当前应用。</li>
          <li>
            409：同一幂等键对应的参数发生变化，或报价超过
            max_points。查找原业务单，确认是否要创建新任务。
          </li>
          <li>422：根据模型的参数定义、素材角色与数量修正请求。</li>
          <li>
            429：等待 Retry-After，再用原任务 ID 查询；不要重复创建业务请求。
          </li>
          <li>
            503：服务暂不可用，保留原请求键和参数。排查时附接口响应的
            request_id，不要附完整 Key。
          </li>
        </ul>
      </section>
      <section id="direct-upload" class="dev-card dev-panel">
        <h2>文件直传与素材输入</h2>
        <p>
          使用同应用 Key 请求 <code>POST /api/open/v1/files/uploads</code>，提交
          filename、size 和 content_type。返回字段位于响应根对象。
        </p>
        <p>
          按照票据中的 <code>upload.method</code>、<code>upload.url</code>
          和全部 <code>upload.headers</code> 上传文件，然后用同应用 Key 调用
          <code>complete_url</code> 完成校验。不要向存储地址发送 HiSpeed Key。
        </p>
        <p>
          将返回的 <code>file_id</code> 和模型要求的 role 放入生成请求的
          <code>input_files</code>。素材角色与数量以模型目录的
          <code>file_inputs</code> 为准，每个 required_groups
          至少提供一个角色。参考音频不能代替图生视频所需的图片。
        </p>
        <p>
          浏览器使用 File/Blob 上传时由浏览器设置
          Content-Length，其余签名请求头须保持不变。票据到期后重新申请。小文件也可使用
          <code>POST /api/open/v1/files</code> 的 multipart 上传。
        </p>
        <p v-if="hiDataApi">
          控制台可上传本地文件，也可从当前应用的历史生成结果中选择素材。
          请保留上传返回的 <code>file_id</code>，便于在同一应用中复用。
        </p>
        <p v-else>
          本地存储实例的直传票据接口返回 501，改用 multipart
          上传即可；在线体验会自动切换。 使用同应用 Key 请求
          <code>GET /files/{file_id}</code> 可读取素材信息，
          <code>GET /files/{file_id}/download</code> 可预览原素材。
          图生图需上传图片；图生视频的首帧模式需一张图片，首尾帧模式需按顺序上传两张图片。
          生成完成后，API
          返回结果地址；控制台的“请求”详情也会展示输入素材和生成结果。
        </p>
      </section>
      <section id="setup" class="dev-card dev-panel">
        <h2>可选：安装 HiSpeed 接入 SDK</h2>
        <div class="dev-tabs">
          <button
            v-for="tab in languages"
            :key="tab.id"
            :class="{ selected: language === tab.id }"
            @click="language = tab.id"
          >
            {{ tab.name }}
          </button>
        </div>
        <p>
          {{
            language === "python"
              ? "Python 3.10+ 的 hidata-sdk 包"
              : "Node.js 20+ 的 @hidata/sdk 包"
          }}从 HiSpeed
          项目的本地源码安装。将命令中的路径换成实际仓库位置，在自己的服务端项目目录执行。
        </p>
        <pre tabindex="0" data-doc="install">{{
          language === "python"
            ? "python -m pip install /path/to/hispeed/sdks/python"
            : "npm install /path/to/hispeed/sdks/javascript"
        }}</pre>
        <p>
          在<RouterLink :to="go('developer-keys')">应用与密钥</RouterLink
          >页面创建应用并签发密钥，将其保存在服务端环境变量
          <code>HIDATA_API_KEY</code>。将
          <code>HIDATA_BASE_URL</code> 设为以下地址。
        </p>
        <pre tabindex="0">{{ base }}</pre>
      </section>
      <section id="generate" class="dev-card dev-panel">
        <div class="dev-panel-heading">
          <h2>调用模型</h2>
          <RouterLink :to="go('developer-models')"
            >浏览模型 <Right
          /></RouterLink>
        </div>
        <div class="dev-tabs">
          <button
            v-for="(ex, key) in examples"
            :key="key"
            :class="{ selected: scenario === key }"
            @click="scenario = key"
          >
            {{ ex.name }}
          </button>
        </div>
        <p>
          将 <code>HIDATA_MODEL</code> 设为已发布的{{
            examples[scenario].name
          }}模型 ID。<span v-if="scenario === 'audio'"
            >选择带有系统音色默认值的语音模型。</span
          ><span v-if="scenario === 'video'"
            >将
            <code>HIDATA_INPUT_FILE</code> 设为首帧或参考图的本地路径。</span
          >使用 <code>HIDATA_OUTPUT_FILE</code> 指定保存首个结果的文件路径。
        </p>
        <p v-if="available.length" class="dev-caption">
          当前可用
          <RouterLink
            v-for="m in available"
            :key="m.id"
            :to="go('developer-model', { modelId: m.id })"
            class="dev-doc-model"
            >{{ m.id }}</RouterLink
          >
        </p>
        <p>
          为每次新生成设置唯一的 <code>HIDATA_REQUEST_KEY</code>，例如一个
          UUID。服务端保存本次幂等键和请求体，遇到提交响应丢失时，沿用相同的素材
          ID、参数和积分上限重试。
        </p>
        <div class="dev-panel-heading">
          <h3>{{ language === "python" ? "Python" : "Node.js" }} 示例</h3>
          <button class="dev-link" @click="copy(generation)">复制示例</button>
        </div>
        <pre tabindex="0" data-doc="generate">{{ generation }}</pre>
        <p class="dev-caption">
          每个示例将报价作为积分上限。任务受理后保存
          <code>task_id</code>，超时可用
          <code>GET /generations/{task_id}</code> 继续查询。多结果任务可逐个下载
          <code>outputs</code>。
        </p>
      </section>
      <section id="webhook" class="dev-card dev-panel">
        <div class="dev-panel-heading">
          <h2>接收 Webhook</h2>
          <RouterLink :to="go('developer-webhooks')"
            >配置回调 <Right
          /></RouterLink>
        </div>
        <p>
          在当前应用配置公网 HTTPS 接收地址，保存首次显示的签名密钥到
          <code>HIDATA_WEBHOOK_SECRET</code
          >。任务进入成功、失败或取消状态后，HiSpeed 通过 HTTP POST 发送对应的
          <code>generation.succeeded</code>、<code>generation.failed</code> 或
          <code>generation.cancelled</code> 事件。
        </p>
        <p>
          验签后读取
          <code>data.outputs</code>
          中的媒体结果；文本、语音识别、向量、重排和声音 ID 等文本型任务结果位于
          <code>data.text_outputs[].content</code>，内容为文本或 JSON 字符串。
          同一事件重试使用首次终态快照，按事件 ID 去重后处理。
        </p>
        <h3>用原始正文验签</h3>
        <p>
          在 JSON 解析前读取 HTTP 请求正文的原始字节和
          <code>webhook-id</code>、<code>webhook-timestamp</code>、<code
            >webhook-signature</code
          >
          请求头。SDK 将事件 ID、Unix
          时间戳和正文一起校验，默认允许五分钟以内的时钟偏差。
        </p>
        <details>
          <summary>签名格式</summary>
          <p>
            移除签名密钥的 <code>whsec_</code> 前缀并用 Base64 解码。将
            <code>webhook-id</code>、点号、<code>webhook-timestamp</code>
            和点号的 UTF-8 字节拼在原始正文前，用解码后的密钥计算
            HMAC-SHA256。<code>webhook-signature</code> 的值为
            <code>v1,</code> 加上摘要的标准 Base64 编码。
          </p>
        </details>
        <p>
          本地验证时将请求头保存为
          <code>headers.json</code>，将未经改写的正文保存为
          <code>body.bin</code>，在签名有效期内运行示例。
        </p>
        <div class="dev-panel-heading">
          <h3>{{ language === "python" ? "Python" : "Node.js" }} 验签示例</h3>
          <button class="dev-link" @click="copy(signature)">
            复制验签示例
          </button>
        </div>
        <pre tabindex="0" data-doc="verify">{{ signature }}</pre>
        <h3>确认、去重与补偿</h3>
        <ol>
          <li>
            验证成功后，以
            <code>event_id</code>
            为唯一键，将事件和待处理作业在同一事务中持久化。重复事件可直接返回
            2xx。
          </li>
          <li>
            持久化成功后立即返回 2xx，后台再处理
            <code>data.task_id</code>、<code>data.status</code> 和
            <code>data.outputs</code>。验签失败时拒绝请求。
          </li>
          <li>
            投递失败后，平台按 1、5、30、120
            分钟重试，最多自动尝试五次。可在投递记录中重新投递失败事件。重投只发送通知，模型仅执行原任务，积分按该任务结算一次。
          </li>
          <li>
            通知延迟时，用应用的 API Key
            查询任务状态并补齐结果。在发起生成时记录任务 ID，Webhook
            和轮询可共用同一份业务记录。
          </li>
        </ol>
        <p class="dev-caption">
          修改地址或轮换密钥后，新受理任务使用新配置。旧任务保留受理时的地址和签名密钥，请在相应投递结束后移除旧密钥。
        </p>
      </section>
      <p v-if="notice" role="status" class="dev-caption">{{ notice }}</p>
    </div>
  </div>
</template>
<script setup lang="ts">
import ConnectionGuide from "./ConnectionGuide.vue";
import { computed, ref } from "vue";
import { Right } from "@element-plus/icons-vue";
import { publicBaseUrl } from "./api";
import { hiDataApi } from "./hidata-compat";
import { useWorkspace } from "./workspace";
import {
  examples,
  generationExample,
  signatureExample,
  type Language,
  type UseCase,
} from "./sdk-guide";
const { go, models } = useWorkspace();
const routeHash = typeof window !== "undefined" ? window.location.hash : "";
const activeHash = ref(routeHash || "#quickstart");
const sectionGroups = [
  {
    title: "Getting Started",
    items: [
      { id: "quickstart", name: "三项配置快速接入" },
      { id: "protocol", name: "接口与状态排错" },
      { id: "publish", name: "模型与报价" },
    ],
  },
  {
    title: "Protocols & Media",
    items: [{ id: "direct-upload", name: "文件直传与素材输入" }],
  },
  {
    title: "SDK & Webhooks",
    items: [
      { id: "setup", name: "安装与服务端鉴权" },
      { id: "generate", name: "Python / Node.js 调用" },
      { id: "webhook", name: "接收与验签 Webhook" },
    ],
  },
];
const languages: { id: Language; name: string }[] = [
  { id: "python", name: "Python" },
  { id: "javascript", name: "Node.js" },
];
const language = ref<Language>("python"),
  scenario = ref<UseCase>("image"),
  notice = ref("");
const base = publicBaseUrl();
const generation = computed(() =>
    generationExample(language.value, scenario.value),
  ),
  signature = computed(() => signatureExample(language.value));
const available = computed(() =>
  models.value.filter(
    (m) =>
      m.task_type === examples[scenario.value].task &&
      (scenario.value !== "audio" || "speaker" in m.parameters),
  ),
);
async function copy(value: string) {
  try {
    await navigator.clipboard.writeText(value);
    notice.value = "示例已复制。";
  } catch {
    notice.value = "请选中代码并手动复制。";
  }
}
</script>
