import assert from "node:assert/strict";
import test from "node:test";
import {
  displayTask,
  taskNumber,
  transactionLabel,
} from "../src/entities/payment/points-display.ts";

test("ledger metadata prefers task_id and falls back to the legacy task_no", () => {
  assert.equal(taskNumber({ task_id: "GT-2", task_no: "GT-1" }), "GT-2");
  assert.equal(taskNumber({ task_no: "GT-1" }), "GT-1");
  assert.equal(taskNumber({ task_id: "", task_no: "GT-1" }), "GT-1");
  assert.equal(taskNumber({ task_id: null, task_no: "GT-1" }), "GT-1");
  for (const metadata of [undefined, null, {}, { task_id: "", task_no: null }, { payment_no: "PY-1" }]) {
    assert.equal(taskNumber(metadata), "");
  }
});

test("billing preserves task references and distinguishes settlement from ledger changes", () => {
  const active = { task_no: "GT-1", status: "processing", quoted_point: 120, cost_point: 0 };
  assert.equal(displayTask(active).number, "GT-1");
  assert.equal(displayTask(active).costLabel, "待结算");
  assert.equal(displayTask(active).quoteLabel, "预估 120 积分");
  const done = displayTask({ ...active, task_id: "GT-2", status: "success", cost_point: 80 });
  assert.equal(done.number, "GT-2");
  assert.equal(done.costLabel, "80 积分");
  assert.equal(done.quoteLabel, "预估 120 积分");
  assert.equal(taskNumber({ task_id: "GT-2" }), "GT-2");
  for (const status of ["failed", "cancelled"]) {
    const task = displayTask({ ...active, status });
    assert.equal(task.costLabel, "0 积分");
    assert.equal(task.quoteLabel, "");
  }
  const billed = displayTask({ ...active, status: "failed", cost_point: 3 });
  assert.equal(billed.statusLabel, "失败已计费");
  assert.equal(billed.costLabel, "3 积分");
  const label = (transaction_type, change_amount) => transactionLabel({ transaction_type, change_amount });
  assert.equal(label("task_cost", -120), "任务积分预扣");
  assert.equal(label("task_refund", 120), "任务积分退回");
  assert.equal(label("task_adjustment", 40), "任务差额退回");
  assert.equal(label("task_adjustment", -20), "任务差额补扣");
});
