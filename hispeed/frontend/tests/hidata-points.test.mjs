import assert from "node:assert/strict";
import test from "node:test";
import {
  displayTask,
  taskNumber,
  transactionLabel,
} from "../src/pages/payment/ui/points-display.ts";

test("production task numbers are preserved in usage and ledger metadata", () => {
  const row = {
    task_no: "GT-123",
    cost_point: 10,
    quoted_point: 30,
    status: "failed",
  };
  assert.deepEqual(displayTask(row), {
    ...row,
    number: "GT-123",
    statusLabel: "失败已计费",
    costLabel: "10 积分",
    quoteLabel: "预估 30 积分",
  });
  assert.equal(taskNumber({ task_no: row.task_no }), row.task_no);
  assert.equal(taskNumber({ task_id: "local" }), "local");
  assert.equal(taskNumber(undefined), "");
});

test("zero on an active job is pending and transaction direction comes from HiData", () => {
  const row = { task_id: "GT-456", cost_point: 0, quoted_point: 30 };
  assert.equal(displayTask({ ...row, status: "running" }).costLabel, "待结算");
  assert.equal(
    displayTask({ ...row, status: "cancelled" }).costLabel,
    "0 积分",
  );
  assert.equal(
    transactionLabel({ transaction_type: "task_adjustment", change_amount: 2 }),
    "任务差额退回",
  );
  assert.equal(
    transactionLabel({
      transaction_type: "task_adjustment",
      change_amount: -2,
    }),
    "任务差额补扣",
  );
});
