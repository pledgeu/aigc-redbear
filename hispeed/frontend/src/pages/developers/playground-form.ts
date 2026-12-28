import { computed, ref, watch, type Ref } from "vue";
import { useRoute } from "vue-router";
import {
  api,
  humanError,
  type Model,
  type GenerationInput,
  type InputFile,
} from "./api";
import { samplePrompt } from "./capabilities";
import { mediaCategory } from "./model-access";
import {
  compatibleFiles,
  fileInputProblems,
  mediaCounts,
  videoPickerRules,
  videoReferenceProblem,
} from "./file-inputs";
import {
  formParameters,
  isMusicSourceField,
  museParameterProblem,
  suggestedMediaMode,
  unavailableParameters,
  videoModeProblem,
  videoRequiresExtension,
  visibleParameters,
  optionLabel,
} from "./form-display";
import {
  parseParameterJson,
  requestFingerprint,
  requiresParameterJson,
} from "./parameter-json";

/** Form state belongs to a particular application, model and reuse selection. */
export function usePlaygroundForm(
  model: Readonly<Ref<Model | undefined>>,
  appId: Readonly<Ref<string | undefined>>,
  generatorCategory: Readonly<Ref<string>>,
  {
    onReset,
    onScopeChange,
  }: { onReset: () => void; onScopeChange: () => void },
) {
  const route = useRoute();
  const message = ref("");
  const files = ref<InputFile[]>([]);
  const uploading = ref(false);
  const restoring = ref(false);
  const sampleCursor = ref(0);

  const uploadKey = computed(() =>
    JSON.stringify([
      appId.value,
      model.value?.id,
      route.query.reuse,
      route.query.example,
    ]),
  );

  const switchNotice = ref("");
  const params = ref<Record<string, unknown>>({});
  const seedancePanel = computed(() => {
    const item = model.value;
    return item?.id === "doubao-seedance-2-5-260628" &&
      ["resolution", "duration", "ratio", "generate_audio", "return_last_frame", "output_format"]
        .every((name) => item.parameters[name]);
  });
  const showExtraSettings = ref(false);
  const inherited = ["duration", "ratio", "generate_audio", "seed", "omni_reference_task_type", "web_search"];
  const isSuno = computed(() => ["music", "suno-music"].includes(model.value?.id ?? ""));
  const showSourceFields = ref(false);
  const collapsedFields = computed(() => {
    const item = model.value;
    if (!item || !isSuno.value || (params.value.operation ?? "generate") !== "generate") return [];
    return Object.keys(item.parameters).filter((name) => {
      const value = params.value[name];
      return isMusicSourceField(name) && !requiredParameter(name, item.parameters[name]?.required)
        && (value == null || value === "");
    });
  });
  const otherParameters = computed(() => {
    const rules = visibleParameters(model.value?.parameters || {});
    if (seedancePanel.value) {
      if (!showExtraSettings.value) return {};
      for (const name of ["resolution", "duration", "ratio", "generate_audio", "return_last_frame", "output_format"])
        delete rules[name];
      if (params.value.draft_task_id)
        for (const name of [...inherited, "draft"]) delete rules[name];
    }
    if (rules.mode?.enum?.length) delete rules.mode;
    for (const name of unavailable.value) delete rules[name];
    if (!showSourceFields.value)
      for (const name of collapsedFields.value) delete rules[name];
    if (rules.operation && isSuno.value)
      return { operation: rules.operation, ...rules };
    return rules;
  });
  const prompt = ref("");
  const parameterJson = ref("{}");
  const manualJsonMode = ref(false);
  // Keep JSON (including unfinished edits) only in this workspace and page.
  const jsonDrafts = new Map<string, string>();
  const draftKey = (item: Model) => JSON.stringify([item.id, item.model_version]);

  const structuredParameters = computed(() =>
    requiresParameterJson(model.value?.input_schema || {}),
  );
  const jsonMode = computed(
    () => manualJsonMode.value || structuredParameters.value,
  );
  const jsonParameters = computed(() =>
    jsonMode.value
      ? parseParameterJson(
          parameterJson.value,
          model.value?.input_schema?.required,
        )
      : { value: null, error: "" },
  );

  // A cleared select and an omitted JSON field both use publication defaults.
  const defaults = computed<Record<string, unknown>>(() => ({
    ...Object.fromEntries(
      Object.entries(model.value?.parameters || {})
        .filter(([, rule]) => rule.default !== undefined)
        .map(([name, rule]) => [name, rule.default]),
    ),
    ...model.value?.defaults,
  }));
  const draftParameters = computed(() =>
    jsonMode.value
      ? (jsonParameters.value.value ?? {})
      : formParameters(params.value, model.value?.parameters || {}),
  );
  const quality = computed(
    () => draftParameters.value.quality ?? defaults.value.quality,
  );
  const resolution = computed(
    () => draftParameters.value.resolution ?? defaults.value.resolution,
  );
  const allowedModes = computed(() => {
    const item = model.value;
    return item?.parameters.mode?.enum?.filter(
      (mode) => !videoModeProblem(item.id, quality.value, mode, resolution.value),
    );
  });
  const suggestedMode = computed(() => {
    const item = model.value;
    if (!item?.file_inputs || !files.value.length) return;
    return suggestedMediaMode(
      item.defaults.mode ??
        item.parameters.mode?.default ??
        "text-to-" + item.modality,
      allowedModes.value,
      mediaCounts(item.file_inputs, files.value),
      item.id,
    );
  });

  const followsSource = computed(() =>
    files.value.some((file) => file.role === "first_frame") ||
    ["edit", "extend"].includes(String(draftParameters.value.omni_reference_task_type)),
  );

  const selectedParameters = computed(() => {
    const parameters: Record<string, unknown> = { ...draftParameters.value };
    if (seedancePanel.value && !jsonMode.value) {
      if (parameters.draft_task_id) {
        for (const name of [...inherited, "draft"]) delete parameters[name];
      } else {
        if (followsSource.value) parameters.ratio = "adaptive";
        if (parameters.omni_reference_task_type === "edit") parameters.duration = -1;
        if (parameters.draft) parameters.resolution = "480p";
      }
    }
    // Older backends apply the pure text default to an omitted mode.
    // Only complete the request, never rewrite the JSON draft or an explicit mode.
    if (parameters.mode === undefined && suggestedMode.value)
      parameters.mode = suggestedMode.value;
    return parameters;
  });
  const unavailable = computed(() =>
    unavailableParameters(
      model.value?.id,
      selectedParameters.value.mode ?? model.value?.defaults.mode,
    ),
  );
  const input = computed<GenerationInput>(() => {
    const parameters = { ...selectedParameters.value };
    for (const name of unavailable.value) delete parameters[name];
    return {
      model: model.value?.id || "",
      prompt: prompt.value.trim(),
      ...(files.value.length ? { input_files: files.value } : {}),
      parameters,
    };
  });

  const pickerRules = computed(() => {
    const item = model.value;
    const rules = item?.file_inputs;
    if (!rules || item?.modality !== "video") return rules;
    return videoPickerRules(
      rules,
      item.id,
      input.value.parameters.mode,
      quality.value,
      !!autoVideoModes.value,
    );
  });

  const referenceNote = computed(() => {
    const item = model.value;
    if (
      item?.id === "seedance-2-5-special" &&
      quality.value === "标准" &&
      resolution.value === "1080p" &&
      input.value.parameters.mode === "reference" &&
      files.value.length
    )
      return "1080p 参考生成可能暂不可用，若无法报价请改用 720p。";
    if (
      item?.id === "seedance-2-0-special" &&
      item.file_inputs &&
      quality.value === "标准" &&
      input.value.parameters.mode === "reference" &&
      mediaCounts(item.file_inputs, files.value).videos
    )
      return "若标准档暂时无法使用参考视频，可改选快速或高清档。切换后请重新核对报价。";
    return "";
  });

  const parameterProblem = computed(() => {
    const error = jsonMode.value
      ? jsonParameters.value.error
      : parseParameterJson(
          JSON.stringify(input.value.parameters),
          model.value?.input_schema?.required,
        ).error;
    const item = model.value;
    if (error) return error;
    if (seedancePanel.value) {
      const values = input.value.parameters;
      if (values.draft_task_id) {
        if (files.value.length) return "复用样片时请移除其他素材。";
        if (!["1080p", "4k"].includes(String(values.resolution)))
          return "复用样片时请选择 1080p 或 4K。";
      } else {
        const missing = ["resolution", "duration", "ratio", "generate_audio"].filter((k) => values[k] == null);
        if (missing.length) return "请在参数中设置 " + missing.join("、") + "。";
        if (typeof values.duration !== "number" || !Number.isInteger(values.duration) ||
            (values.duration !== -1 && (values.duration < 4 || values.duration > 30)))
          return "手动时长需为 4 至 30 的整数秒，也可选择自动。";
        if (followsSource.value && values.ratio !== "adaptive") return "当前模式的宽高比需设为 adaptive。";
        if (values.omni_reference_task_type === "edit" && values.duration !== -1)
          return "视频编辑的时长需设为 -1，跟随源视频。";
        if (values.draft && values.resolution !== "480p") return "样片仅支持 480p。";
      }
    }
    if (!item?.file_inputs) return "";
    const { mode, omni_reference_task_type: task } = input.value.parameters;
    const counts = mediaCounts(item.file_inputs, files.value);
    if (item.id === "muse-video") {
      // Extension history can include the old default or the final 20 seconds.
      // Reject explicit incompatible JSON choices instead of ignoring them.
      if (jsonMode.value) {
        const name = unavailable.value.find((key) => {
          const value = selectedParameters.value[key];
          return (
            value !== undefined &&
            value !== item.defaults[key] &&
            !(key === "duration" && (value === "10" || value === "20"))
          );
        });
        if (name) return `当前生成方式不支持 ${name}，请从参数 JSON 移除。`;
      }
      const problem = museParameterProblem(
        input.value.parameters,
        item.defaults,
        counts.images,
      );
      if (problem) return problem;
    }
    const modeProblem = videoModeProblem(
      item.id,
      quality.value,
      mode,
      resolution.value,
    );
    if (modeProblem) return modeProblem;
    const referenceProblem = videoReferenceProblem(
      item.id,
      { ...defaults.value, ...input.value.parameters },
      counts,
    );
    if (referenceProblem) return referenceProblem;
    if (item.parameters.omni_reference_task_type) {
      if ((task === "edit" || task === "extend") && !counts.videos)
        return "视频编辑和续写需要参考视频。";
      if (
        counts.audios &&
        files.value.some((file) => file.role === "first_frame")
      )
        return "首尾帧不能与参考音频混用，请改用参考图或移除音频。";
    }
    const choices = item.parameters.mode?.enum;
    if (counts.videos && videoRequiresExtension(item.id, choices)) {
      if (item.id === "muse-video") {
        if (counts.videos !== 1 || counts.images > 1 || counts.audios)
          return "视频续写需要一段源视频，可另外添加一张参考图片。";
      } else if (files.value.length !== 1)
        return "当前模型只支持续写单个视频，请移除其他素材或切换支持混合参考的模型。";
      if (mode !== undefined && mode !== "extend")
        return "此模型的视频素材只能用于续写，请切换到视频续写模式。";
    }
    const fallback = item.defaults.mode ?? item.parameters.mode?.default;
    if (
      mode === undefined &&
      files.value.length &&
      (fallback === "text-to-image" || fallback === "text-to-video") &&
      !suggestedMode.value
    )
      return "默认模式不支持这些素材，请切换生成方式或移除不兼容的素材。";
    return "";
  });

  function requiredParameter(name: string, legacyRequired?: boolean) {
    const required = model.value?.input_schema?.required;
    return Boolean(
      legacyRequired || (Array.isArray(required) && required.includes(name)),
    );
  }

  function arrayChoices(items: unknown): string[] {
    if (
      !items ||
      typeof items !== "object" ||
      !("enum" in items) ||
      !Array.isArray(items.enum)
    )
      return [];
    return items.enum.filter(
      (value): value is string => typeof value === "string",
    );
  }

  function selectParameterMode(json: boolean) {
    if (json === jsonMode.value) return;
    if (json)
      parameterJson.value = JSON.stringify(input.value.parameters, null, 2);
    else {
      if (structuredParameters.value || jsonParameters.value.error) return;
      params.value = { ...jsonParameters.value.value };
    }
    clearAutoMode();
    manualJsonMode.value = json;
  }

  function fillSamplePrompt() {
    if (!model.value) return;
    sampleCursor.value = (sampleCursor.value + 1) % 3;
    prompt.value = samplePrompt(model.value, sampleCursor.value);
  }

  // Re-evaluate the whole selection against the original text default.
  // Choosing a mode manually or restoring a request freezes that choice.
  const autoMode = ref<string>();
  const autoVideoModes = computed(() => {
    const item = model.value;
    if (item?.modality !== "video") return;
    const fallback = item.defaults.mode ?? item.parameters.mode?.default;
    if (fallback !== undefined && fallback !== "text-to-video") return;
    const automatic = jsonMode.value
      ? jsonParameters.value.value?.mode === undefined
      : autoMode.value || params.value.mode === undefined;
    if (automatic) return allowedModes.value;
  });
  function clearAutoMode() {
    autoMode.value = undefined;
    switchNotice.value = "";
  }

  function refreshAutoMode() {
    if (jsonMode.value || !autoMode.value) return;
    switchNotice.value = "";
    const mode = suggestedMode.value ?? autoMode.value;
    if (mode !== params.value.mode && mode !== autoMode.value)
      switchNotice.value =
        "已根据素材切换至" + optionLabel("mode", mode) + "。";
    params.value.mode = mode;
  }

  watch(
    [quality, resolution],
    () => {
      if (files.value.length) refreshAutoMode();
    },
    { flush: "sync" },
  );

  function setFiles(next: InputFile[]) {
    if (!model.value?.file_inputs) return;
    files.value = next;
    switchNotice.value = "";
    refreshAutoMode();
  }

  function applyDefaults() {
    params.value = { ...defaults.value };
    // UI choices are explicit. Do not change Ark's omitted-field semantics.
    if (seedancePanel.value)
      Object.assign(params.value, { resolution: "720p", ratio: "16:9", duration: 5,
        generate_audio: true, return_last_frame: false, output_format: "mp4" });
    showExtraSettings.value = false;
    const mode = params.value.mode;
    autoMode.value =
      mode === "text-to-image" || mode === "text-to-video" ? mode : undefined;
    parameterJson.value = JSON.stringify(params.value, null, 2);
  }

  function resetForm() {
    clearAutoMode();
    switchNotice.value = "";
    if (!model.value) return;
    showSourceFields.value = false;
    jsonDrafts.delete(draftKey(model.value));
    prompt.value = "";
    files.value = [];
    applyDefaults();
    message.value = "";
    onReset();
  }

  const ready = computed(
    () =>
      !!input.value.model &&
      !!input.value.prompt &&
      !restoring.value &&
      !parameterProblem.value &&
      !uploading.value &&
      fileInputProblems(
        pickerRules.value,
        files.value,
        input.value.parameters.mode,
      ).length === 0,
  );

  const fingerprint = computed(() => requestFingerprint(input.value));

  watch(
    [model, appId, () => route.query.example, () => route.query.reuse],
    async ([item, app, example, reuse], previous, clean) => {
      const [prior, priorApp] = previous;
      const keepDraft = !!(
        app &&
        priorApp === app &&
        generatorCategory.value &&
        item &&
        prior &&
        prior.id !== item.id &&
        mediaCategory(prior) === generatorCategory.value &&
        !reuse &&
        example == null
      );
      if (!keepDraft) jsonDrafts.clear();
      else if (prior) {
        if (manualJsonMode.value || requiresParameterJson(prior.input_schema))
          jsonDrafts.set(draftKey(prior), parameterJson.value);
        else jsonDrafts.delete(draftKey(prior));
      }
      showSourceFields.value = false;
      clearAutoMode();
      const priorFiles = files.value;
      switchNotice.value = "";
      let current = true;
      clean(() => {
        current = false;
      });
      onScopeChange();
      files.value = [];
      uploading.value = false;
      restoring.value = Boolean(item && app && typeof reuse === "string");
      message.value = "";
      if (!item) return;
      manualJsonMode.value = false;
      if (!keepDraft) prompt.value = samplePrompt(item, Number(example || 0));
      applyDefaults();
      if (keepDraft && prior) {
        const draft = jsonDrafts.get(draftKey(item));
        if (draft !== undefined) {
          manualJsonMode.value = true;
          parameterJson.value = draft;
        }
        const kept = compatibleFiles(
          prior.file_inputs,
          item.file_inputs,
          priorFiles,
          input.value.parameters.mode,
        );
        setFiles(kept);
        const omitted = priorFiles.length - kept.length;
        switchNotice.value = [
          "已保留提示词和 " + kept.length + " 份素材。",
          draft !== undefined ? "已恢复此模型的高级参数。" : "已使用新模型的默认参数。",
          omitted
            ? "已移除 " + omitted + " 份不兼容素材，可从素材库重新选择。"
            : "",
          switchNotice.value,
        ].join("");
      }
      if (app && typeof reuse === "string") {
        const controller = new AbortController();
        clean(() => controller.abort());
        try {
          const old = await api.task(app, reuse, controller.signal);
          if (!current) return;
          if (old.model !== item.id) throw new Error("此任务使用了其他模型。");

          if (old.parameters.mode !== autoMode.value) clearAutoMode();
          prompt.value = old.prompt;
          params.value = { ...old.parameters };
          if (seedancePanel.value && !old.parameters.draft_task_id) {
            // Preserve legacy automatic duration and aspect ratio on reuse.
            params.value = { ...defaults.value, ...old.parameters };
          }
          if (seedancePanel.value && (old.parameters.draft_task_id || old.parameters.draft ||
              ["edit", "extend"].includes(String(old.parameters.omni_reference_task_type))))
            showExtraSettings.value = true;
          parameterJson.value = JSON.stringify(params.value, null, 2);
          files.value = (old.input_files || []).map(({ file_id, role }) => ({
            file_id,
            role,
          }));
        } catch (e) {
          if (current) {
            prompt.value = "";
            message.value = humanError(e);
          }
        } finally {
          if (current) restoring.value = false;
        }
      }
    },
    { immediate: true },
  );

  return {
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
  };
}
