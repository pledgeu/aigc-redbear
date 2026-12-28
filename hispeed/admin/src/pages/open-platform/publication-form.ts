import { computed, reactive, ref, watch } from "vue";
import { call, type EligibleModel } from "./api";

function parseObject(value: string, label: string): Record<string, unknown> {
  try {
    const parsed = JSON.parse(value);
    if (parsed && typeof parsed === "object" && !Array.isArray(parsed))
      return parsed;
  } catch {}
  throw new Error(label + "须填写有效的 JSON 对象。");
}

/** Isolate private credentials from public model settings and payloads. */
export function usePublicationForm() {
  const source = ref("connection"),
    selection = ref("");
  const eligible = ref<EligibleModel[]>([]),
    eligibleLoading = ref(false),
    eligibleError = ref("");
  const identity = (item: EligibleModel) =>
    JSON.stringify([item.model_code, item.task_type]);
  const chosen = computed(() =>
    eligible.value.find((item) => identity(item) === selection.value),
  );
  const needsSpeaker = computed(() =>
    Boolean(chosen.value?.parameters.speaker),
  );
  const voices = computed(() =>
    (chosen.value?.parameters.speaker?.enum || []).filter(
      (item): item is string => typeof item === "string",
    ),
  );
  const schemaText = ref("{}"),
    defaultsText = ref("{}"),
    speaker = ref("");
  watch(chosen, (model) => {
    const defaults = { ...model?.defaults };
    speaker.value =
      typeof defaults.speaker === "string" ? defaults.speaker : "";
    if (needsSpeaker.value) delete defaults.speaker;
    schemaText.value = JSON.stringify(model?.parameters || {}, null, 2);
    defaultsText.value = JSON.stringify(defaults, null, 2);
  });
  async function loadEligible() {
    if (eligibleLoading.value) return;
    eligibleLoading.value = true;
    eligibleError.value = "";
    try {
      eligible.value = (
        await call<{ items: EligibleModel[] }>("/eligible-models")
      ).items;
    } catch (e) {
      eligible.value = [];
      eligibleError.value =
        e instanceof Error ? e.message : "无法读取已接入模型";
    } finally {
      eligibleLoading.value = false;
    }
  }
  const credentialMode = ref("encrypted");
  const form = reactive({
    label: "",
    base_url: "",
    upstream_model: "",
    api_key: "",
    secret_ref: "",
  });
  const release = reactive({
    connection_id: "",
    public_id: "",
    display_name: "",
    description: "",
    provider_cost_cny: "",
    size: "1024x1024",
  });

  function connectionPayload() {
    return {
      label: form.label,
      base_url: form.base_url,
      upstream_model: form.upstream_model,
      ...(credentialMode.value === "encrypted"
        ? { api_key: form.api_key }
        : { secret_ref: form.secret_ref }),
    };
  }

  function publicationPayload() {
    const fields = {
      public_id: release.public_id,
      display_name: release.display_name,
      description: release.description,
    };
    if (source.value === "registered") {
      const model = chosen.value;
      if (!model) throw new Error("请选择已接入模型。");
      const parameters = parseObject(schemaText.value, "公开参数"),
        defaults = parseObject(defaultsText.value, "默认参数");
      if (needsSpeaker.value) {
        if (!speaker.value.trim() || !parameters.speaker)
          throw new Error("请保留 speaker 参数，并填写支持的默认音色。");
        defaults.speaker = speaker.value.trim();
      }
      return {
        ...fields,
        model_code: model.model_code,
        task_type: model.task_type,
        parameters,
        defaults,
      };
    } else {
      return {
        ...fields,
        connection_id: release.connection_id,
        provider_cost_cny: release.provider_cost_cny,
        defaults: { size: release.size },
        parameters: { size: { type: "string", enum: [release.size] } },
      };
    }
  }

  return {
    form,
    release,
    source,
    selection,
    eligible,
    eligibleError,
    eligibleLoading,
    loadEligible,
    chosen,
    identity,
    voices,
    speaker,
    needsSpeaker,
    defaultsText,
    schemaText,
    credentialMode,
    connectionPayload,
    publicationPayload,
  };
}
