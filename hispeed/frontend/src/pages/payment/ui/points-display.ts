type TaskReference = { task_id?: string; task_no?: string };

export type Task = TaskReference & {
  title: string;
  model_name: string;
  status: string;
  cost_point: number;
  quoted_point: number;
  created_at: string;
};

export type Transaction = {
  transaction_no: string;
  transaction_type: string;
  change_amount: number;
  balance_after: number;
  description: string;
  metadata?: TaskReference & {
    payment_no?: string;
    third_party_trade_no?: string;
  };
  created_at: string;
};

export const taskNumber = (item?: TaskReference) =>
  item?.task_id || item?.task_no || "";

const statusLabels: Record<string, string> = {
  success: "已结算",
  failed: "生成失败",
  cancelled: "已取消",
  pending: "等待处理",
  queued: "排队中",
  running: "生成中",
  processing: "处理中",
};

const points = (amount: number) => amount.toLocaleString("zh-CN") + " 积分";

export function displayTask(item: Task) {
  // The server can confirm a charge even when a chat stream was interrupted.
  const failed = item.status === "failed" || item.status === "cancelled";
  const settled = item.status === "success" || failed;
  const showQuote =
    !settled ||
    ((!failed || item.cost_point > 0) && item.quoted_point !== item.cost_point);
  return {
    ...item,
    number: taskNumber(item),
    statusLabel:
      item.status === "failed" && item.cost_point > 0
        ? "失败已计费"
        : statusLabels[item.status] || item.status,
    // A zero cost on an active task is a placeholder until settlement.
    costLabel: settled ? points(item.cost_point) : "待结算",
    quoteLabel: showQuote ? "预估 " + points(item.quoted_point) : "",
  };
}

const transactionLabels: Record<string, string> = {
  referral_reward: "邀请好友返利",
  referral_reversal: "邀请返利收回",
  order_grant: "充值 / 套餐发放",
  task_cost: "任务积分预扣",
  task_refund: "任务积分退回",
  admin_adjustment: "账户积分调整",
  admin_refund: "退款扣回积分",
  register_grant: "注册赠送",
  points_expired: "积分到期",
};

export function transactionLabel(item: Transaction) {
  const type = item.transaction_type;
  if (type.startsWith("task_recovery_charge")) return "恢复任务扣费";
  if (type.startsWith("task_recovery_refund")) return "恢复任务返还";
  if (/^membership_\d+$/.test(type)) return "会员积分发放";
  if (type === "task_adjustment") {
    if (item.change_amount > 0) return "任务差额退回";
    if (item.change_amount < 0) return "任务差额补扣";
    return "任务差额结算";
  }
  return transactionLabels[type] || "积分调整";
}
