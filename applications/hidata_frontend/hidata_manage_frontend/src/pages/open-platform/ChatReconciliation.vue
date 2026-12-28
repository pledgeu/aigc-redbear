<template>
  <section class="op-card">
    <div class="op-card-head">
      <div>
        <h2>聊天异常核账</h2>
        <p>
          流中断且缺少费用回执的任务保留冻结，不会自动再次生成。核对供应商流水后完成结算。
        </p>
      </div>
      <button class="ghost-btn" :disabled="busy" @click="load">
        刷新待核账任务
      </button>
    </div>
    <p v-if="error" class="notice error" role="alert">{{ error }}</p>
    <p v-if="message" class="notice" role="status">{{ message }}</p>
    <div v-if="rows.length" class="op-table-wrap">
      <table class="admin-table">
        <thead>
          <tr>
            <th>任务 / 模型</th>
            <th>用户</th>
            <th>预留积分</th>
            <th>供应商请求号</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="row in rows" :key="row.task_id">
            <td>
              <code>{{ row.task_id }}</code
              ><br />{{ row.model }}
            </td>
            <td>{{ row.user_id }}</td>
            <td>{{ row.quoted_points }}</td>
            <td>
              <code>{{
                row.supplier_request_id || "未收到请求号，请先向供应商核实"
              }}</code>
            </td>
            <td>
              <button
                class="ghost-btn sm"
                :disabled="busy"
                @click="select(row)"
              >
                填写核账凭据
              </button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <p v-else-if="!busy" class="op-empty">暂无待核账聊天。</p>
    <form v-if="selected" @submit.prevent="submit">
      <h3>核账任务 {{ selected.task_id }}</h3>
      <label class="op-field"
        ><span>供应商确认的结果</span>
        <select v-model="form.resolution">
          <option value="refund">确认未计费，退回预留</option>
          <option value="charge">确认已计费，按实际成本结算</option>
        </select>
      </label>
      <label v-if="form.resolution === 'charge'" class="op-field"
        ><span>供应商实际成本（人民币元）</span>
        <input
          v-model="form.supplier_cost_cny"
          type="number"
          min="0.00000001"
          step="0.00000001"
          required
        />
      </label>
      <label class="op-field"
        ><span>流水或工单凭据编号</span
        ><input
          v-model.trim="form.receipt_id"
          required
          minlength="8"
          maxlength="200"
      /></label>
      <label class="op-field"
        ><span>核实说明</span
        ><textarea
          v-model.trim="form.reason"
          required
          minlength="10"
          maxlength="1000"
          rows="3"
        />
      </label>
      <p class="op-hint">
        按该任务创建时的价格结算且不超过预留积分。该任务将记为失败，处理结果进入审计日志。
      </p>
      <div class="op-actions">
        <button class="primary-btn" :disabled="busy" type="submit">
          确认凭据并完成核账
        </button>
        <button
          class="ghost-btn"
          :disabled="busy"
          type="button"
          @click="selected = null"
        >
          取消
        </button>
      </div>
    </form>
  </section>
</template>
<script setup lang="ts">
import { onMounted, reactive, ref } from "vue";
import { call } from "./api";
interface PendingChat {
  task_id: string;
  model: string;
  user_id: number;
  quoted_points: number;
  supplier_request_id: string | null;
}
const rows = ref<PendingChat[]>([]),
  selected = ref<PendingChat | null>(null);
const busy = ref(false),
  error = ref(""),
  message = ref("");
const form = reactive({
  resolution: "refund",
  supplier_cost_cny: "",
  receipt_id: "",
  reason: "",
});
async function load() {
  busy.value = true;
  error.value = "";
  try {
    rows.value = (
      await call<{ items: PendingChat[] }>("/chat-reconciliations?limit=100")
    ).items;
  } catch (e) {
    error.value = e instanceof Error ? e.message : "读取失败";
  } finally {
    busy.value = false;
  }
}
function select(row: PendingChat) {
  selected.value = row;
  message.value = "";
  error.value = "";
  Object.assign(form, {
    resolution: "refund",
    supplier_cost_cny: "",
    receipt_id: "",
    reason: "",
  });
}
async function submit() {
  if (!selected.value || busy.value) return;
  busy.value = true;
  error.value = "";
  message.value = "";
  try {
    const result = await call<{ charged_points: number }>(
      `/requests/${encodeURIComponent(selected.value.task_id)}/chat-reconciliation`,
      {
        ...form,
        supplier_cost_cny:
          form.resolution === "refund" ? "0" : form.supplier_cost_cny,
      },
    );
    selected.value = null;
    message.value = `核账已记录，实际扣除 ${result.charged_points} 积分。`;
    await load();
  } catch (e) {
    error.value = e instanceof Error ? e.message : "核账失败";
  } finally {
    busy.value = false;
  }
}
onMounted(load);
</script>
