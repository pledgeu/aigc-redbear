<template>
  <fieldset class="video-cost-editor" :disabled="disabled">
    <legend>视频成本与附加计费</legend>
    <div class="editor-grid">
      <label
        >编辑规则<select v-model="phase">
          <option value="quote_rule">预估扣费</option>
          <option value="settlement_rule">完成后结算</option>
        </select></label
      >
      <label
        >成本币种<select
          :value="config.currency"
          @change="setConfig('currency', value($event))"
        >
          <option>CNY</option>
          <option>USD</option>
        </select></label
      >
      <label class="full"
        >成本来源<input
          :value="config.provider_price_source"
          @input="setConfig('provider_price_source', value($event))"
      /></label>
    </div>
    <label v-if="canSync" class="check"
      ><input v-model="syncRules" type="checkbox" />
      修改计费字段时同步预估与结算</label
    >
    <ProviderQuoteCosts v-if="rule.strategy === 'provider_quote'" :config="config" />
    <template v-else-if="rule.strategy === 'video_per_call'">
      <table class="admin-table"><thead><tr><th>分辨率</th><th>成本（{{ config.currency }} / 条）</th><th>售价（{{ config.currency }} / 条）</th></tr></thead><tbody>
        <tr v-for="(price, key) in callPrices" :key="key"><td>{{ key }}</td><td><input :aria-label="`${key} 每条成本`" :value="price" type="number" min="0" step="any" required @input="setMap('price_per_call', String(key), value($event))" /></td><td>{{ retail(price) }}</td></tr>
      </tbody></table>
      <p class="hint">按每条成功生成的视频计费，不乘视频秒数或参考素材数量。预估与结算默认同步；售价可通过成本倍数或每条固定单价调整，已提交任务保留原报价。</p>
    </template>
    <template v-else-if="rule.strategy === 'video_duration'">
      <table class="admin-table">
        <thead>
          <tr>
            <th>分辨率 / 输入条件</th>
            <th>成本（{{ config.currency }} / 秒）</th>
            <th>售价（{{ config.currency }} / 秒）</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="(price, key) in prices" :key="key">
            <td>
              {{ String(key).replace("_with_video_input", " · 有参考视频") }}
            </td>
            <td>
              <input
                :aria-label="`${key} 每秒成本`"
                :value="price"
                type="number"
                min="0"
                step="any"
                required
                @input="setMap('price_per_second', String(key), value($event))"
              />
            </td>
            <td>{{ retail(price) }}</td>
          </tr>
        </tbody>
      </table>
      <div class="editor-grid">
        <label class="check"
          ><input
            :checked="rule.bill_input_duration === true"
            type="checkbox"
            @change="setRule('bill_input_duration', checked($event))"
          />
          输入视频按秒计费</label
        >
        <label class="check"
          ><input
            :checked="rule.bill_output_duration !== false"
            type="checkbox"
            @change="setRule('bill_output_duration', checked($event))"
          />
          输出视频按秒计费</label
        >
        <label
          >免费参考图片数<input
            aria-label="免费参考图片数"
            :value="rule.included_input_image_count || 0"
            type="number"
            min="0"
            step="1"
            required
            @input="
              setRule('included_input_image_count', Number(value($event)))
            "
        /></label>
        <label
          >超出图片成本（{{ config.currency }} / 张）<input
            aria-label="超出图片成本"
            :value="rule.additional_input_image_price || 0"
            type="number"
            min="0"
            step="any"
            required
            @input="setRule('additional_input_image_price', value($event))"
          /><small
            >售价：{{ retail(rule.additional_input_image_price || 0) }} /
            张</small
          ></label
        >
        <label
          >附加倍数计算<select
            :value="rule.multiplier_mode || 'product'"
            @change="setRule('multiplier_mode', value($event))"
          >
            <option value="maximum">多个条件取最高倍数</option>
            <option value="product">多个条件相乘</option>
          </select></label
        >
        <label v-for="(label, role) in roles" :key="role"
          >{{ label }}成本倍数<input
            :aria-label="`${label}成本倍数`"
            :value="roleMultipliers[role] || 1"
            type="number"
            min="0.0001"
            step="any"
            required
            @input="setMap('input_role_multipliers', role, value($event))"
        /></label>
      </div>
      <div v-for="field in conditionFields" :key="field">
        <p>
          {{
            field === "request_parameter_multipliers"
              ? "参数条件成本倍数"
              : "参数条件附加成本"
          }}
        </p>
        <div
          v-for="row in conditions(field)"
          :key="`${row.parameter}:${row.option}`"
          class="condition-row"
        >
          <label
            >{{ parameterLabel(row.parameter, row.option)
            }}<input
              :aria-label="`${row.parameter}:${row.option}`"
              :value="row.amount"
              type="number"
              :min="field === 'request_parameter_multipliers' ? 0.0001 : 0"
              step="any"
              required
              @input="
                setCondition(field, row.parameter, row.option, value($event))
              "
          /></label>
          <button
            type="button"
            class="ghost-btn"
            @click="removeCondition(field, row.parameter, row.option)"
          >
            移除条件
          </button>
        </div>
      </div>
      <div class="condition-row">
        <select v-model="newCondition" aria-label="添加附加条件">
          <option value="audio">生成声音</option>
          <option value="extend">视频延长</option>
          <option value="pro">专业模式</option>
          <option value="search">联网搜索</option></select
        ><button type="button" class="ghost-btn" @click="addCondition">
          添加条件
        </button>
      </div>
      <p class="hint">
        附加倍数作用于时长费用；超额图片和固定附加成本单独相加，最后按售价倍数计算。参考音频默认
        1 倍表示不加价。固定单价模式按整条视频售价计费。
      </p>
    </template>
    <template v-else-if="rule.strategy === 'video_token'">
      <div class="editor-grid">
        <label
          >有参考视频成本 / 百万 Token<input
            :value="rule.with_video_input_per_million"
            type="number"
            min="0"
            step="any"
            required
            @input="
              setRule('with_video_input_per_million', value($event))
            " /></label
        ><label
          >无参考视频成本 / 百万 Token<input
            :value="rule.without_video_input_per_million"
            type="number"
            min="0"
            step="any"
            required
            @input="setRule('without_video_input_per_million', value($event))"
        /></label>
      </div>
      <p class="hint">
        此模型按 Token 结算，预估时长费用与最终结算规则分别配置。
      </p>
    </template>
    <p v-else>此计费策略可在下方完整规则中修改。</p>
  </fieldset>
</template>
<script setup lang="ts">
import ProviderQuoteCosts from '../../../components/ProviderQuoteCosts.vue'
import { computed, ref } from "vue";
const props = defineProps<{
  config: Record<string, unknown>;
  disabled: boolean;
  multiplier: string;
  fixed: boolean;
}>();
const emit = defineEmits<{ update: [config: Record<string, unknown>] }>();
const phase = ref("quote_rule"),
  syncRules = ref(true),
  newCondition = ref("audio");
const object = (value: unknown): Record<string, unknown> =>
  value && typeof value === "object" && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : {};
const rule = computed(() => object(props.config[phase.value]));
const callPrices = computed(() => object(rule.value.price_per_call));
const prices = computed(() => object(rule.value.price_per_second));
const roleMultipliers = computed(() =>
  object(rule.value.input_role_multipliers),
);
const canSync = computed(
  () =>
    object(props.config.quote_rule).strategy ===
    object(props.config.settlement_rule).strategy,
);
const roles = {
  input_video: "输入视频",
  reference_video: "参考视频",
  reference_audio: "参考音频",
};
const conditionFields = [
  "request_parameter_multipliers",
  "request_parameter_surcharges",
] as const;
function value(event: Event) {
  return (event.target as HTMLInputElement).value;
}
function checked(event: Event) {
  return (event.target as HTMLInputElement).checked;
}
function retail(amount: unknown) {
  return props.fixed
    ? "按整条固定价"
    : (Number(amount) * Number(props.multiplier)).toLocaleString("zh-CN", {
        maximumFractionDigits: 6,
      });
}
function setConfig(key: string, value: unknown) {
  emit("update", { ...props.config, [key]: value });
}
function setRule(key: string, value: unknown) {
  const config = {
    ...props.config,
    [phase.value]: { ...rule.value, [key]: value },
  };
  if (syncRules.value && canSync.value) {
    const other =
      phase.value === "quote_rule" ? "settlement_rule" : "quote_rule";
    config[other] = { ...object(props.config[other]), [key]: value };
  }
  emit("update", config);
}
function setMap(field: string, key: string, amount: string) {
  setRule(field, { ...object(rule.value[field]), [key]: amount });
}
function conditions(field: string) {
  return Object.entries(object(rule.value[field])).flatMap(
    ([parameter, values]) =>
      Object.entries(object(values)).map(([option, amount]) => ({
        parameter,
        option,
        amount,
      })),
  );
}
function setCondition(
  field: string,
  parameter: string,
  option: string,
  amount: string,
) {
  const map = object(rule.value[field]);
  setRule(field, {
    ...map,
    [parameter]: { ...object(map[parameter]), [option]: amount },
  });
}
function removeCondition(field: string, parameter: string, option: string) {
  const map = { ...object(rule.value[field]) };
  const options = { ...object(map[parameter]) };
  delete options[option];
  if (Object.keys(options).length) map[parameter] = options;
  else delete map[parameter];
  setRule(field, map);
}
function parameterLabel(parameter: string, option: string) {
  return `${({ generate_audio: "生成声音", "provider_options.mode": "视频模式", "provider_options.web_search": "联网搜索" } as Record<string, string>)[parameter] || parameter} = ${option}`;
}
function addCondition() {
  const [field, parameter, option, amount] = (
    {
      audio: ["request_parameter_multipliers", "generate_audio", "true", "1.5"],
      extend: [
        "request_parameter_multipliers",
        "provider_options.mode",
        "extend",
        "1.2",
      ],
      pro: [
        "request_parameter_multipliers",
        "provider_options.mode",
        "wan-pro",
        "1.5",
      ],
      search: [
        "request_parameter_surcharges",
        "provider_options.web_search",
        "true",
        "0.05",
      ],
    } as Record<string, string[]>
  )[newCondition.value]!;
  if (field && parameter && option && amount)
    setCondition(field, parameter, option, amount);
}
</script>
<style scoped>
input[type="checkbox"] {
  width: 16px !important;
  height: 16px !important;
  min-height: 16px !important;
  padding: 0 !important;
  flex: 0 0 16px;
  margin: 0;
}
.condition-row button {
  white-space: nowrap;
  flex-shrink: 0;
}
.video-cost-editor {
  margin: 18px 0;
  padding: 16px;
  border: 1px solid #414750;
  border-radius: 10px;
  min-width: 0;
}
.editor-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 14px;
  margin: 12px 0;
}
.editor-grid label,
.condition-row label {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.editor-grid .full {
  grid-column: 1/-1;
}
input:not([type="checkbox"]),
select {
  box-sizing: border-box;
  max-width: 100%;
  width: 100%;
  padding: 8px;
  color: inherit;
  background: #181b20;
  border: 1px solid #414750;
  border-radius: 6px;
}
.check {
  display: flex !important;
  flex-direction: row !important;
  align-items: center;
  gap: 8px;
}
.condition-row {
  display: flex;
  align-items: end;
  gap: 12px;
  margin: 10px 0;
}
.hint,
small {
  font-size: 12px;
  color: #8996a8;
  line-height: 1.6;
}
table {
  width: 100%;
  margin: 14px 0;
}
td input {
  max-width: 160px !important;
}
fieldset:disabled {
  opacity: 0.65;
}
@media (max-width: 640px) {
  .editor-grid {
    grid-template-columns: 1fr;
  }
}
</style>
