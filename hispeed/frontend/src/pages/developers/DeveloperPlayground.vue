<template>
  <nav v-if="!generatorCategory" class="dev-breadcrumb" aria-label="面包屑导航">
    <RouterLink :to="go('developer-dashboard')">首页</RouterLink>
    <span>/</span>
    <RouterLink :to="go('developer-models')">探索</RouterLink>
    <template v-if="model">
      <span>/</span>
      <strong>{{ model.name }}</strong>
    </template>
  </nav>

  <header v-if="generatorCategory" class="dev-generator-heading">
    <div>
      <h1>{{ mediaLabels[generatorCategory] }}生成器</h1>
      <p>
        {{ generatorModels.length }} 个可用模型 ·
        {{ active?.name || "选择应用后开始创作" }}
      </p>
    </div>
    <nav class="dev-segmented" aria-label="AI 生成器类别">
      <RouterLink
        v-for="category in mediaCategories"
        :key="category"
        :class="{ active: generatorCategory === category }"
        :to="go('developer-generator-' + category)"
      >
        {{ mediaLabels[category] }}
      </RouterLink>
    </nav>
  </header>

  <p v-if="catalog.loading.value" class="dev-empty">正在读取模型…</p>
  <p v-else-if="catalog.error.value" class="dev-alert">
    {{ catalog.error.value }}
    <button type="button" @click="catalog.refresh">重试</button>
  </p>
  <p v-else-if="!selectedModel" class="dev-empty">当前账号无法使用此模型。</p>
  <p v-else-if="selectedModel && isTextModel(selectedModel)" class="dev-empty">
    <a :href="TEXT_MODELS_URL">前往 OpenHiRouter 使用文本模型 ↗</a>
  </p>
  <template v-else-if="model">
    <div v-if="!generatorCategory" class="dev-play-hero">
      <div class="dev-play-title-row">
        <div class="dev-play-identity">
          <span class="dev-model-icon lg" :data-modality="model.modality">
            <component :is="mediaIcon(model.modality)" />
          </span>
          <h1>
            {{ modelPath(model) }}
          </h1>
          <button
            type="button"
            class="dev-icon-button sm"
            title="复制模型 ID"
            aria-label="复制模型 ID"
            @click="copyId"
          >
            <CopyDocument />
          </button>
          <RouterLink
            class="dev-icon-button sm"
            :to="go('developer-docs')"
            title="查看接入文档"
            aria-label="查看接入文档"
          >
            <Document />
          </RouterLink>
        </div>

        <div class="dev-play-actions">
          <button
            type="button"
            class="dev-action sm"
            :aria-pressed="preferences.favorites.includes(model.id)"
            @click="toggleFavorite(model.id)"
          >
            <StarFilled v-if="preferences.favorites.includes(model.id)" />
            <Star v-else />
            {{
              preferences.favorites.includes(model.id) ? "已收藏" : "添加到收藏"
            }}
          </button>
          <button type="button" class="dev-action sm" @click="copyId">
            {{ copyText || "复制 ID" }}
          </button>
          <button
            type="button"
            class="dev-action sm"
            @click="setTab(!showCode)"
          >
            {{ showCode ? "返回体验" : "API 代码" }}
          </button>
        </div>
      </div>

      <p class="dev-play-desc">
        {{
          model.description ||
          `${model.name} 支持网页体验和 REST API 调用，生成前可查看预计积分。`
        }}
      </p>

      <div class="dev-play-tags">
        <span class="dev-task-tag">{{
          taskLabels[model.task_type] || model.task_type
        }}</span>
        <code class="dev-id-chip">API 模型 ID：{{ model.id }}</code>
      </div>
    </div>

    <div v-if="!generatorCategory" class="dev-tabs">
      <button
        type="button"
        :class="{ selected: !showCode }"
        @click="setTab(false)"
      >
        体验
      </button>
      <button
        type="button"
        :class="{ selected: showCode }"
        @click="setTab(true)"
      >
        API
      </button>
      <RouterLink :to="go('developer-history', {}, { model: model.id })"
        >历史</RouterLink
      >
      <RouterLink :to="go('developer-docs')">SDK 指南</RouterLink>
    </div>

    <button
      v-if="generatorCategory && showCode"
      type="button"
      class="dev-action dev-gap-bottom"
      @click="setTab(false)"
    >
      ← 返回创作设置
    </button>
    <div v-if="showCode" class="dev-api-doc-layout">
      <aside class="dev-card dev-api-toc" aria-label="本页目录">
        <span class="dev-api-toc-title">本页目录</span>
        <a href="#api-quickstart">快速开始</a>
        <a href="#api-auth">身份验证</a>
        <a href="#api-schema">输入参数</a>
        <a href="#api-webhooks">回调与素材</a>
      </aside>

      <article class="dev-card dev-api-article">
        <header class="dev-api-header">
          <div class="dev-api-badges">
            <span class="dev-pill-blue">异步生成</span>
            <span class="dev-task-tag">{{
              taskLabels[model.task_type] || model.task_type
            }}</span>
          </div>
          <h2>{{ model.id }} API</h2>
          <p class="dev-play-desc">
            {{
              model.description ||
              `通过统一 REST 推理接口调用 ${model.name}，支持同步/异步轮询、报价校验与 Webhook 回调。`
            }}
          </p>
          <div class="dev-endpoint-bar">
            <code>POST {{ endpointUrl }}</code>
            <button type="button" class="dev-action sm" @click="copyEndpoint">
              <CopyDocument />
              {{ endpointCopied ? "已复制" : "复制" }}
            </button>
          </div>
          <div class="dev-actions">
            <RouterLink class="dev-action primary sm" :to="go('developer-keys')"
              >获取 API 密钥</RouterLink
            >
            <a
              class="dev-action sm"
              href="/api/open/v1/openapi.json"
              target="_blank"
              rel="noopener noreferrer"
              >OpenAPI ↗</a
            >
            <RouterLink class="dev-action sm" :to="go('developer-docs')"
              >完整接入指南 ↗</RouterLink
            >
          </div>
        </header>

        <section id="api-quickstart" class="dev-api-section">
          <h3>快速开始</h3>
          <p class="dev-caption">
            下方示例已自动同步当前在线体验表单中的提示词与参数，支持直接复制并在服务端运行。
          </p>
          <CodeExample
            v-if="!restoring && !parameterProblem"
            :model="model"
            :input="input"
          />
          <p v-else-if="parameterProblem" class="dev-caption">
            修正参数 JSON 后即可生成当前请求的调用代码。
          </p>
        </section>

        <section id="api-auth" class="dev-api-section">
          <h3>身份验证</h3>
          <p class="dev-caption">
            所有接口均通过 HTTP Header 携带当前应用的 HiSpeed API Key 进行鉴权：
          </p>
          <pre tabindex="0">Authorization: Bearer $HIDATA_API_KEY</pre>
          <template
            v-if="
              !hiDataApi &&
              model.protocols?.wavespeed?.available &&
              model.protocols.wavespeed.sdk_base_path
            "
          >
            <h3>WaveSpeed SDK</h3>
            <p>
              在服务端使用当前应用的密钥。SDK 会自动追加 <code>/api/v3</code>。
            </p>
            <pre tabindex="0">
Base URL  {{ sdkBaseUrl }}
Model ID  {{ model.protocols.wavespeed.model }}</pre>
            <template v-if="seedancePanel && model.protocols.wavespeed.defaults?.aspect_ratio && !parameterProblem && !restoring">
              <p>用 HiSpeed Key 调用兼容接口时，将参数放在 JSON 顶层。比例使用 aspect_ratio，原生接口使用 parameters.ratio。提示词只需描述内容。</p>
              <pre tabindex="0">POST {{ sdkBaseUrl }}/api/v3/{{ model.protocols.wavespeed.model }}
{{ waveExample }}</pre>
              <p>文生与参考生成默认 720p、5 秒、16:9、有声、MP4。参考素材请使用本应用上传的文件。单首帧用 first_frame，参考图用 reference_images。</p>
            </template>
            <RouterLink
              class="dev-link"
              :to="{ ...go('developer-docs'), hash: '#protocol' }"
            >
              上传素材、获取报价与批量查询
            </RouterLink>
          </template>
        </section>

        <section id="api-schema" class="dev-api-section">
          <h3>输入参数</h3>
          <div class="dev-scroll">
            <table class="dev-table">
              <thead>
                <tr>
                  <th>参数名</th>
                  <th>类型</th>
                  <th>默认值 / 可选范围</th>
                  <th>说明</th>
                </tr>
              </thead>
              <tbody>
                <tr>
                  <td>
                    <code>{{ isSpeech(model) ? "text" : "prompt" }}</code>
                    <span class="dev-pill-blue sm">required</span>
                  </td>
                  <td><code>string</code></td>
                  <td class="dev-muted-cell">—</td>
                  <td>
                    {{
                      isSpeech(model)
                        ? "需要朗读的文本内容"
                        : "描述生成目标的提示词"
                    }}
                  </td>
                </tr>
                <tr v-for="(rule, name) in model.parameters" :key="name">
                  <td>
                    <code>{{ name }}</code>
                    <span
                      v-if="requiredParameter(name, rule.required)"
                      class="dev-pill-blue sm"
                      >required</span
                    >
                  </td>
                  <td>
                    <code>{{
                      Array.isArray(rule.type)
                        ? rule.type.join(" | ")
                        : rule.type || "string"
                    }}</code>
                  </td>
                  <td>
                    <code v-if="rule.default !== undefined || model.defaults[name] !== undefined">{{
                      JSON.stringify(model.defaults[name] ?? rule.default)
                    }}</code>
                    <span v-else class="dev-muted-cell">—</span>
                    <small v-if="rule.enum?.length"
                      >可选: {{ rule.enum.join(", ") }}</small
                    >
                  </td>
                  <td>
                    {{ rule.description || rule.title || labels[name] || "—" }}
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </section>

        <section id="api-webhooks" class="dev-api-section">
          <h3>回调与素材</h3>
          <p class="dev-caption">
            需要任务完成自动回调或大文件直传？前往
            <RouterLink :to="go('developer-webhooks')"
              >Webhook 回调设置</RouterLink
            >
            或查阅
            <RouterLink
              :to="{ ...go('developer-docs'), hash: '#direct-upload' }"
              >文件直传与素材输入指南</RouterLink
            >。
          </p>
        </section>
      </article>
    </div>

    <div
      v-show="!showCode"
      class="dev-play-layout"
      :class="{ 'dev-generator-layout': generatorCategory }"
    >
      <section class="dev-card dev-panel dev-play-form-panel">
        <div class="dev-panel-heading compact">
          <h2>{{ generatorCategory ? "创作设置" : "输入" }}</h2>
          <div class="dev-segmented" role="group" aria-label="参数编辑方式">
            <button
              type="button"
              :class="{ active: !jsonMode }"
              :disabled="structuredParameters || !!jsonParameters.error"
              @click="selectParameterMode(false)"
            >
              {{ generatorCategory ? "表单" : "Form" }}
            </button>
            <button
              type="button"
              :class="{ active: jsonMode }"
              @click="selectParameterMode(true)"
            >
              {{ generatorCategory ? "高级参数" : "JSON" }}
            </button>
          </div>
        </div>

        <p v-if="restoring" class="dev-empty" role="status">
          正在读取历史参数与素材…
        </p>
        <form v-else class="dev-form" @submit.prevent="submit">
          <label v-if="generatorCategory" class="dev-generator-model">
            <span class="dev-field-key">模型</span>
            <select
              aria-label="生成模型"
              :value="model.id"
              :disabled="
                generationBusy || uploading || restoring || lockedRetry
              "
              @change="selectGeneratorModel"
            >
              <option
                v-for="item in generatorModels"
                :key="item.id"
                :value="item.id"
              >
                {{ item.name }}
              </option>
            </select>
            <small
              >{{ modelPath(model) }} ·
              {{ modelTask(model, input.parameters.mode) }}</small
            >
          </label>
          <div v-if="generatorCategory" class="dev-studio-links">
            <button type="button" class="dev-micro-btn" @click="setTab(true)">
              查看 API
            </button>
            <button
              type="button"
              class="dev-micro-btn"
              :aria-pressed="preferences.favorites.includes(model.id)"
              @click="toggleFavorite(model.id)"
            >
              {{
                preferences.favorites.includes(model.id)
                  ? "★ 已收藏"
                  : "☆ 收藏模型"
              }}
            </button>
            <button
              type="button"
              class="dev-micro-btn"
              @click="scrollToPanel('gallery')"
            >
              最近生成 ↓
            </button>
          </div>
          <p v-if="switchNotice" role="status" class="dev-caption">
            {{ switchNotice }}
          </p>
          <p v-if="referenceNote" class="dev-caption">
            {{ referenceNote }}
          </p>
          <label v-if="!jsonMode && model.parameters.mode?.enum?.length">
            <span class="dev-field-key">生成方式</span>
            <select
              v-model="params.mode"
              :disabled="uploading"
              aria-label="生成方式"
              @change="clearAutoMode"
              :required="
                requiredParameter('mode', model.parameters.mode.required)
              "
            >
              <option :value="undefined">默认</option>
              <option
                v-for="mode in model.parameters.mode.enum"
                :key="String(mode)"
                :value="mode"
                :disabled="!allowedModes?.includes(mode)"
              >
                {{ optionLabel("mode", mode) }}
              </option>
            </select>
          </label>
          <div class="dev-field-block">
            <div class="dev-field-label-row">
              <span class="dev-field-key">
                {{
                  generatorCategory
                    ? isSpeech(model)
                      ? "朗读文本"
                      : "提示词"
                    : isSpeech(model)
                      ? "text"
                      : "prompt"
                }}<em aria-hidden="true">*</em>
                <small v-if="!generatorCategory">{{
                  isSpeech(model) ? "朗读文本" : "提示词"
                }}</small>
              </span>
              <button
                type="button"
                class="dev-micro-btn"
                @click="fillSamplePrompt"
              >
                ✦ 示例提示词
              </button>
            </div>
            <textarea
              v-model="prompt"
              required
              rows="4"
              maxlength="20000"
              :aria-label="isSpeech(model) ? '朗读文本' : '提示词'"
              :placeholder="
                isSpeech(model) ? '输入需要朗读的文本…' : '描述希望生成的内容…'
              "
            />
            <small v-if="seedancePanel" class="dev-field-help">
              提示词只需描述画面和声音。请在下方{{ jsonMode ? "参数 JSON" : "参数表单" }}设置分辨率、时长、宽高比、音频和尾帧。
            </small>
            <PromptTools
              :key="uploadKey"
              :app="active?.id"
              :prompt="prompt"
              :video="mediaCategory(model) === 'video'"
              @apply="prompt = $event"
            />
          </div>

          <p
            v-if="
              model.id === 'muse-video' && input.parameters.mode === 'extend'
            "
            class="dev-caption"
          >
            上传一段不超过 10 秒的视频，可另加一张参考图。续写后总时长为 20
            秒，画幅和分辨率跟随源视频。
          </p>
          <FileInputs
            v-if="pickerRules?.max_files"
            :key="uploadKey"
            :rules="pickerRules"
            :app="active?.id || ''"
            :mode="input.parameters.mode"
            :auto-video-modes="autoVideoModes"
            :files="files"
            @update:files="setFiles"
            @busy="uploading = $event"
          />

          <template v-if="jsonMode">
            <label>
              <span class="dev-field-key">
                parameters <small>参数 JSON</small>
              </span>
              <textarea
                v-model="parameterJson"
                rows="10"
                spellcheck="false"
                required
                class="dev-mono-textarea"
              />
            </label>
            <details class="dev-schema-details">
              <summary>查看参数 Schema</summary>
              <pre>{{ JSON.stringify(model.input_schema, null, 2) }}</pre>
            </details>
          </template>

          <template v-else>
            <template v-if="seedancePanel">
              <SeedanceSettings
                :values="input.parameters"
                :follows-source="followsSource"
                @change="(name, value) => (params[name] = value)"
              />
              <button
                type="button"
                class="dev-micro-btn"
                :aria-expanded="showExtraSettings"
                @click="showExtraSettings = !showExtraSettings"
              >
                {{ showExtraSettings ? "收起更多设置" : "更多设置 · 种子、水印、样片与参考模式" }}
              </button>
            </template>
            <label v-for="(rule, name) in otherParameters" :key="name">
              <span class="dev-field-key">
                {{
                  generatorCategory ? rule.title || labels[name] || name : name
                }}<em v-if="requiredParameter(name, rule.required)">*</em>
                <small v-if="!generatorCategory">{{
                  rule.title || labels[name] || ""
                }}</small>
              </span>
              <select
                v-if="rule.type === 'array' && arrayChoices(rule.items).length"
                multiple
                :value="params[name] || []"
                :aria-label="String(rule.title || name)"
                @change="
                  params[name] = Array.from(
                    ($event.target as HTMLSelectElement).selectedOptions,
                    (option) => option.value,
                  )
                "
              >
                <option
                  v-for="value in arrayChoices(rule.items)"
                  :key="value"
                  :value="value"
                >
                  {{ value }}
                </option>
              </select>
              <textarea
                v-else-if="rule.type === 'array'"
                :value="
                  Array.isArray(params[name])
                    ? (params[name] as string[]).join('\n')
                    : ''
                "
                rows="5"
                placeholder="每行填写一项"
                :required="requiredParameter(name, rule.required)"
                @input="
                  params[name] = ($event.target as HTMLTextAreaElement).value
                    .split('\n')
                    .filter((line) => line.trim().length)
                "
              />
              <select
                v-else-if="rule.enum"
                v-model="params[name]"
                :required="requiredParameter(name, rule.required)"
              >
                <option :value="undefined">默认</option>
                <option
                  v-for="val in rule.enum"
                  :key="String(val)"
                  :value="val"
                >
                  {{ optionLabel(name, val) }}
                </option>
              </select>
              <select
                v-else-if="rule.type === 'boolean'"
                v-model="params[name]"
                :required="requiredParameter(name, rule.required)"
              >
                <option :value="undefined">默认</option>
                <option :value="true">开启 (true)</option>
                <option :value="false">关闭 (false)</option>
              </select>
              <input
                v-else-if="rule.type === 'number' || rule.type === 'integer'"
                v-model.number="params[name]"
                type="number"
                :step="rule.type === 'integer' ? 1 : 'any'"
                :min="rule.minimum"
                :max="rule.maximum"
                :required="requiredParameter(name, rule.required)"
              />
              <textarea
                v-else-if="
                  ['lyrics', 'voice_prompt', 'music_style'].includes(name)
                "
                :value="String(params[name] ?? '')"
                rows="3"
                :maxlength="rule.maxLength"
                :required="requiredParameter(name, rule.required)"
                @input="
                  params[name] = ($event.target as HTMLTextAreaElement).value
                "
              />
              <input
                v-else
                v-model="params[name]"
                :type="name === 'callback_url' ? 'url' : 'text'"
                :minlength="rule.minLength"
                :maxlength="rule.maxLength"
                :required="requiredParameter(name, rule.required)"
              />
              <small v-if="rule.description" class="dev-field-help">{{
                fieldHelp(name, rule.description)
              }}</small>
            </label>
            <button
              v-if="collapsedFields.length"
              type="button"
              class="dev-micro-btn"
              :aria-expanded="showSourceFields"
              @click="showSourceFields = !showSourceFields"
            >
              {{ showSourceFields ? "收起" : "展开" }}续写、翻唱和剪辑参数
            </button>
          </template>

          <p v-if="parameterProblem" class="dev-error" role="alert">
            {{ parameterProblem }}
          </p>
          <p v-if="!active" class="dev-caption">
            在线试用需要先选择或创建一个工作空间应用。<RouterLink
              :to="go('developer-keys')"
              >前往创建</RouterLink
            >
          </p>
          <p v-else-if="quoteError" class="dev-error" role="alert">
            {{ quoteError }}
            <button type="button" class="dev-link" @click="quoteRevision++">
              重取报价
            </button>
          </p>
          <p v-else-if="quoteBusy" class="dev-caption">正在计算所需积分…</p>
          <p v-if="message" class="dev-error" role="alert">{{ message }}</p>

          <div class="dev-play-submit-bar">
            <button
              type="button"
              class="dev-action dev-reset-btn"
              :disabled="generationBusy || resultLoading || uploading"
              @click="resetForm"
            >
              清除
            </button>
            <button
              class="dev-action brand dev-run"
              :disabled="
                generationBusy ||
                resultLoading ||
                retryAt > 0 ||
                !active ||
                !ready ||
                (!lockedRetry && !quote)
              "
            >
              <span
                v-if="generationBusy || resultLoading"
                class="dev-button-spinner"
                aria-hidden="true"
              ></span>
              {{
                submitting
                  ? "正在提交…"
                  : resultLoading
                    ? "加载结果…"
                    : generationBusy
                      ? "生成中…"
                      : retryAt
                        ? "请稍后重试"
                        : lockedRetry
                          ? "恢复上次提交"
                          : quote
                            ? `生成 · ${points(quote.quoted_points)} 积分`
                            : actionLabel
              }}
            </button>
          </div>
        </form>
      </section>

      <section
        ref="previewPanel"
        class="dev-card dev-panel dev-play-output-panel"
      >
        <div class="dev-output-toolbar">
          <div class="dev-ready-indicator" :data-state="stageState">
            <span class="dev-ready-dot"></span>
            <span>{{ stageLabel }}</span>
            <span v-if="startedAt" class="dev-generation-elapsed">{{
              elapsedLabel
            }}</span>
          </div>

          <div class="dev-output-controls">
            <ResultToolbar
              :task="submitting ? null : task"
              :ready="!generationBusy && !resultLoading"
              :refreshing="taskRefreshing"
              :video-player="videoPlayer"
              @refresh="retry"
            />
            <RouterLink
              v-if="taskId"
              class="dev-action sm"
              :to="go('developer-history', { taskId })"
              >任务详情 <Right
            /></RouterLink>
            <div class="dev-segmented" role="group" aria-label="输出展示模式">
              <button
                type="button"
                :class="{ active: outputMode === 'preview' }"
                @click="outputMode = 'preview'"
              >
                预览
              </button>
              <button
                type="button"
                :class="{ active: outputMode === 'json' }"
                @click="outputMode = 'json'"
              >
                JSON
              </button>
            </div>
          </div>
        </div>

        <p v-if="problem" class="dev-alert" role="alert">
          {{ problem }} <button type="button" @click="retry">重试查询</button>
        </p>

        <div
          ref="outputStage"
          class="dev-output-stage"
          :aria-busy="generationBusy || resultLoading"
        >
          <div
            v-if="submitting"
            class="dev-generation-pending"
            role="status"
            aria-live="polite"
          >
            <span class="dev-generation-spinner" aria-hidden="true"></span>
            <strong>正在提交…</strong>
            <span>正在确认报价并受理任务，请稍候。</span>
          </div>
          <div
            v-else-if="lockedRetry && message"
            class="dev-generation-pending"
            role="status"
          >
            <strong>提交结果待确认</strong>
            <span
              >请点击“恢复上次提交”，使用原请求继续查询，避免重复计费。</span
            >
          </div>
          <template v-else-if="task">
            <pre v-if="outputMode === 'json'" class="dev-json-stage">{{
              JSON.stringify(customerTask(task), null, 2)
            }}</pre>
            <TaskOutput
              v-else
              :task="task"
              :app="active?.id"
              primary
              @media-ready="onMediaReady"
            />
          </template>
          <p v-else-if="taskId && !problem" class="dev-empty">
            正在读取已受理任务…
          </p>
          <div v-else-if="!problem" class="dev-preview-empty">
            <template v-if="outputMode === 'json'">
              <pre class="dev-json-stage">{{
                JSON.stringify(input, null, 2)
              }}</pre>
            </template>
            <template v-else>
              <div
                v-if="
                  generatorCategory === 'image' && !model.file_inputs?.min_files
                "
                class="dev-prompt-ideas"
                role="group"
                aria-label="使用示例提示词"
              >
                <button
                  v-for="(idea, index) in artwork"
                  :key="idea.title"
                  type="button"
                  :aria-label="'使用示例提示词 ' + idea.title"
                  :aria-pressed="prompt === idea.prompt"
                  @click="
                    prompt = idea.prompt;
                    sampleCursor = index;
                  "
                >
                  <img :src="idea.image" alt="" loading="lazy" />
                  <span>{{ idea.title }}</span>
                </button>
              </div>
              <span v-else class="dev-empty-icon">
                <component :is="mediaIcon(model.modality)" />
              </span>
              <strong>等待{{ actionLabel }}</strong>
              <span>填写提示词和参数后点击“生成”，结果会显示在这里。</span>
            </template>
          </div>
        </div>
      </section>
    </div>
    <div v-show="!showCode" ref="galleryPanel" class="dev-gallery-panel">
      <RecentOutputs
        v-if="model && (!showCode || taskId)"
        :model="model.id"
        :busy="generationBusy || resultLoading"
        @preview="previewRecent"
        :refresh-key="task?.status === 'succeeded' ? task.task_id : ''"
      />
    </div>
  </template>
</template>

<script setup lang="ts">
import { computed, nextTick, ref, shallowRef, watch } from "vue";
import { artwork } from "./artwork";
import { useRoute, useRouter } from "vue-router";
import {
  CopyDocument,
  Document,
  Right,
  Star,
  StarFilled,
} from "@element-plus/icons-vue";
import {
  api,
  ApiError,
  humanError,
  points,
  publicBaseUrl,
  isTerminal,
  statuses,
  type GenerationInput,
  type Generation,
} from "./api";
import { isSpeech, mediaIcon, mediaLabels, taskLabels } from "./capabilities";
import {
  isTextModel,
  TEXT_MODELS_URL,
  mediaCategories,
  mediaCategory,
  isMediaModel,
  modelPath,
  modelTask,
  generatorModel,
} from "./model-access";
import FileInputs from "./FileInputs.vue";
import SeedanceSettings from "./SeedanceSettings.vue";
import { hiDataApi } from "./hidata-compat";
import { customerTask } from "./customer-view";
import { optionLabel, fieldHelp } from "./form-display";
import PromptTools from "./PromptTools.vue";
import { usePlaygroundForm } from "./playground-form";
import { useGenerationQuote } from "./generation-quote";
import { useWorkspace } from "./workspace";
import { useTaskReader } from "./task-reader";
import CodeExample from "./CodeExample.vue";
import TaskOutput from "./TaskOutput.vue";
import RecentOutputs from "./RecentOutputs.vue";
import ResultToolbar from "./ResultToolbar.vue";
const outputStage = ref<HTMLElement>();
function videoPlayer(url: string) {
  const players = outputStage.value?.querySelectorAll("video");
  return players && Array.from(players).find(video => video.getAttribute("src") === url);
}
const route = useRoute();
const router = useRouter();
const {
  active,
  catalog,
  models,
  go,
  usage,
  wallet,
  preferences,
  toggleFavorite,
} = useWorkspace();

const generatorCategory = computed(() =>
  typeof route.meta?.generatorModality === "string"
    ? route.meta.generatorModality
    : "",
);
const generatorModels = computed(() =>
  models.value.filter(
    (item) =>
      isMediaModel(item) && mediaCategory(item) === generatorCategory.value,
  ),
);
const selectedModel = computed(() =>
  generatorCategory.value
    ? generatorModel(models.value, generatorCategory.value, route.query.model)
    : (models.value.find((m) => m.id === route.params.modelId) ??
      catalog.data?.value?.items.find((m) => m.id === route.params.modelId)),
);
function selectGeneratorModel(event: Event) {
  const id = (event.target as HTMLSelectElement).value;
  if (
    generationBusy.value ||
    uploading.value ||
    restoring.value ||
    lockedRetry.value ||
    !generatorModels.value.some((item) => item.id === id)
  )
    return;
  void router.replace({
    query: {
      ...route.query,
      model: id,
      reuse: undefined,
      example: undefined,
      tab: undefined,
    },
  });
}

watch(
  selectedModel,
  (selected) => {
    if (selected && isTextModel(selected))
      window.location.assign(TEXT_MODELS_URL);
  },
  { immediate: true },
);
// Never initialize uploads, quotes or generation for an external text model.
const model = computed(() => {
  const selected = selectedModel.value;
  return selected && !isTextModel(selected) ? selected : undefined;
});

const outputMode = ref<"preview" | "json">("preview");
const actionLabel = computed(
  () => "生成" + (mediaLabels[model.value?.modality || ""] || "结果"),
);
const showCode = computed(
  () =>
    route.query.tab === "api" &&
    (!generatorCategory.value || route.query.model === model.value?.id),
);
const previewPanel = ref<HTMLElement>();
const galleryPanel = ref<HTMLElement>();
function scrollToPanel(panel: "gallery" | "preview") {
  const target = panel === "gallery" ? galleryPanel : previewPanel;
  void nextTick(() => target.value?.scrollIntoView?.({ block: "start" }));
}
const taskId = ref("");
const acceptedTask = shallowRef<{ app: string; task: Generation } | null>(null);
const startedAt = ref(0),
  stoppedAt = ref(0),
  clockNow = ref(Date.now());
const loadedResult = ref({ taskId: "", ready: false, failed: false });
const submitting = ref(false);
const copyText = ref("");
const endpointCopied = ref(false);
const sdkBaseUrl = computed(() => {
  const path = model.value?.protocols?.wavespeed?.sdk_base_path;
  return path ? new URL(path, publicBaseUrl()).href : "";
});
const endpointUrl = computed(() => `${publicBaseUrl()}/generations`);
const pending = ref<{
  app: string;
  input: GenerationInput;
  key: string;
  fingerprint: string;
  uncertain?: boolean;
} | null>(null);

let submissionVersion = 0;
const appId = computed(() => active.value?.id);
const retryAt = ref(0);
watch(appId, () => { retryAt.value = 0; });
watch(retryAt, (deadline, _, clean) => {
  if (!deadline) return;
  // Only unlock the button. A paid retry must be an explicit user action.
  let timer: number;
  function unlock() {
    const remaining = deadline - Date.now();
    if (remaining > 0)
      timer = window.setTimeout(unlock, Math.min(remaining, 2 ** 31 - 1));
    else retryAt.value = 0;
  }
  unlock();
  clean(() => window.clearTimeout(timer));
});
const {
  seedancePanel,
  showExtraSettings,
  followsSource,
  prompt,
  files,
  uploading,
  restoring,
  uploadKey,
  setFiles,
  pickerRules,
  referenceNote,
  allowedModes,
  autoVideoModes,
  switchNotice,
  sampleCursor,
  fillSamplePrompt,
  resetForm,
  message,
  params,
  parameterJson,
  structuredParameters,
  jsonMode,
  jsonParameters,
  otherParameters,
  collapsedFields,
  showSourceFields,
  selectParameterMode,
  requiredParameter,
  arrayChoices,
  clearAutoMode,
  parameterProblem,
  input,
  ready,
  fingerprint,
} = usePlaygroundForm(model, appId, generatorCategory, {
  onReset() {
    pending.value = null;
  },
  onScopeChange() {
    pending.value = null;
    acceptedTask.value = null;
    startedAt.value = 0;
    stoppedAt.value = 0;
    loadedResult.value = { taskId: "", ready: false, failed: false };
    submissionVersion++;
    submitting.value = false;
    taskId.value = "";
    copyText.value = "";
  },
});
const waveExample = computed(() => {
  const { ratio, ...fields } = input.value.parameters;
  return JSON.stringify({ prompt: input.value.prompt, aspect_ratio: ratio, ...fields,
    input_files: input.value.input_files }, null, 2);
});
const { quote, quoteError, quoteBusy, quoteRevision } = useGenerationQuote(
  appId,
  input,
  fingerprint,
  ready,
);
const lockedRetry = computed(
  () =>
    !!pending.value &&
    pending.value.app === active.value?.id &&
    pending.value.fingerprint === fingerprint.value,
);

const labels: Record<string, string> = {
  speaker: "音色",
  language: "语言",
  emotion: "情感",
  bit_rate: "比特率",
  pitch: "音高",
  enable_subtitle: "生成字幕",
  voice_prompt: "声音描述",
  music_mode: "音乐模式",
  lyrics: "歌词",
  music_style: "音乐风格",
  music_title: "曲名",
  vocal_gender: "人声类型",
  return_last_frame: "返回尾帧",
  draft: "生成样片",
  draft_task_id: "复用样片任务号",
  omni_reference_task_type: "参考任务类型",
  service_tier: "服务等级",
  execution_expires_after: "任务有效期（秒）",
  priority: "任务优先级",
  callback_url: "回调地址（HTTPS）",
  safety_identifier: "终端用户标识",
  web_search: "联网搜索",
  speed: "语速",
  volume: "音量",
  format: "格式",
  sample_rate: "采样率",
  duration: "时长（秒）",
  fps: "帧率",
  resolution: "分辨率",
  aspect_ratio: "宽高比",
  generate_audio: "生成配音",
  negative_prompt: "反向提示词",
  size: "尺寸",
  ratio: "宽高比",
  quality: "画质",
  output_format: "输出格式",
  seed: "随机种子",
  max_images: "图片数量",
  watermark: "水印",
  guidance_scale: "引导强度",
};

const {
  task,
  problem,
  retry,
  loading: taskRefreshing,
} = useTaskReader(
  () => [active.value?.id || "", taskId.value],
  () => acceptedTask.value,
);

const generationBusy = computed(
  () =>
    submitting.value ||
    Boolean(taskId.value && (!task.value || !isTerminal(task.value.status))),
);
const resultLoading = computed(
  () =>
    outputMode.value === "preview" &&
    task.value?.status === "succeeded" &&
    task.value.outputs.length > 0 &&
    (loadedResult.value.taskId !== task.value.task_id ||
      !loadedResult.value.ready),
);
const elapsedLabel = computed(
  () =>
    `${Math.max(0, ((stoppedAt.value || clockNow.value) - startedAt.value) / 1000).toFixed(1)}s`,
);
function onMediaReady(state: {
  taskId: string;
  ready: boolean;
  failed: boolean;
}) {
  if (state.taskId === taskId.value && task.value?.status === "succeeded")
    loadedResult.value = state;
}
watch(
  () =>
    Boolean(
      startedAt.value &&
      !stoppedAt.value &&
      (generationBusy.value || resultLoading.value || lockedRetry.value),
    ),
  (running, _, clean) => {
    if (!running) return;
    clockNow.value = Date.now();
    const timer = window.setInterval(() => {
      clockNow.value = Date.now();
    }, 100);
    clean(() => window.clearInterval(timer));
  },
);

const stageState = computed(() => {
  if (submitting.value) return "submitting";
  if (resultLoading.value) return "loading";
  if (!task.value) return taskId.value ? "running" : "ready";
  return task.value.status;
});

const stageLabel = computed(() => {
  if (submitting.value) return "提交中";
  if (resultLoading.value) return "加载结果";
  if (
    task.value?.status === "succeeded" &&
    loadedResult.value.taskId === task.value.task_id &&
    loadedResult.value.failed
  )
    return "结果预览异常";
  if (!task.value) return taskId.value ? "处理中" : "就绪";
  return statuses[task.value.status] || task.value.status;
});

watch(
  () => [task.value?.status, resultLoading.value] as const,
  ([current, loading], previous) => {
    if (current && isTerminal(current) && !loading && !stoppedAt.value)
      stoppedAt.value = Date.now();
    const old = previous?.[0];
    if (current && current !== old && isTerminal(current)) {
      usage.refresh();
      wallet.refresh();
    }
  },
);

function setTab(code: boolean) {
  void router.replace({
    query: {
      ...route.query,
      ...(generatorCategory.value && model.value
        ? { model: model.value.id }
        : {}),
      tab: code ? "api" : undefined,
    },
  });
}

async function copyId() {
  if (model.value) {
    try {
      await navigator.clipboard.writeText(model.value.id);
      copyText.value = "已复制";
    } catch {
      copyText.value = "请手动复制";
    }
  }
}

async function copyEndpoint() {
  try {
    await navigator.clipboard.writeText(endpointUrl.value);
    endpointCopied.value = true;
    window.setTimeout(() => {
      endpointCopied.value = false;
    }, 1800);
  } catch {
    /* Clipboard is optional. */
  }
}

function previewRecent(result: Generation) {
  const app = active.value?.id;
  if (
    !app ||
    generationBusy.value ||
    resultLoading.value ||
    result.model !== model.value?.id
  )
    return;
  if (taskId.value === result.task_id && outputMode.value === "preview") {
    scrollToPanel("preview");
    return;
  }
  acceptedTask.value = { app, task: result };
  taskId.value = result.task_id;
  loadedResult.value = { taskId: "", ready: false, failed: false };
  startedAt.value = 0;
  stoppedAt.value = 0;
  outputMode.value = "preview";
  scrollToPanel("preview");
}

async function submit() {
  const app = active.value?.id;
  if (!app || generationBusy.value || resultLoading.value || !ready.value || Date.now() < retryAt.value)
    return;
  if (!lockedRetry.value) {
    if (!quote.value || Date.parse(quote.value.expires_at) <= Date.now()) {
      quoteRevision.value++;
      return;
    }
    pending.value = {
      app,
      input: JSON.parse(
        JSON.stringify({
          ...input.value,
          max_points: quote.value.quoted_points,
        }),
      ),
      key: crypto.randomUUID(),
      fingerprint: fingerprint.value,
    };
    startedAt.value = Date.now();
    stoppedAt.value = 0;
  }
  const attempt = pending.value!;
  const scope = uploadKey.value;
  const submission = ++submissionVersion;
  submitting.value = true;
  scrollToPanel("preview");
  taskId.value = "";
  acceptedTask.value = null;
  loadedResult.value = { taskId: "", ready: false, failed: false };
  message.value = "";
  try {
    const result = await api.submit(app, attempt.input, attempt.key);
    if (submission === submissionVersion && uploadKey.value === scope) {
      acceptedTask.value = { app, task: result };
      taskId.value = result.task_id;
      pending.value = null;
      outputMode.value = "preview";
      if (showCode.value) setTab(false);
      if (!isTerminal(result.status)) {
        usage.refresh();
        wallet.refresh();
      }
    }
  } catch (e) {
    if (submission === submissionVersion && uploadKey.value === scope) {
      message.value = humanError(e);
      // A later rejection does not establish that the original POST failed.
      if (
        !attempt.uncertain &&
        e instanceof ApiError &&
        e.status >= 400 &&
        e.status < 500 &&
        ![408, 429].includes(e.status)
      ) {
        pending.value = null;
        quoteRevision.value++;
      } else {
        if (!(e instanceof ApiError && e.status === 429))
          attempt.uncertain = true;
        if (e instanceof ApiError && e.retryAfterMs > 0) {
          retryAt.value = Date.now() + e.retryAfterMs;
          message.value += ` 请等待 ${Math.ceil(e.retryAfterMs / 1000)} 秒后再试。`;
        }
        message.value += " 可用原幂等键恢复提交。";
      }
    }
  } finally {
    if (submission === submissionVersion) submitting.value = false;
  }
}
</script>
