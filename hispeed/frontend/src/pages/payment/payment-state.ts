import type { Settlement } from "./payment-api";

export function paymentViewState(
  result: Settlement | null,
  payment?: { status: string },
) {
  const status = result?.payment_status || payment?.status;
  if (
    result?.settlement_status === "refunded" ||
    result?.order_status === "refunded" ||
    status === "refunded"
  )
    return {
      terminal: true,
      payable: false,
      title: "订单已退款",
      description: "该订单已退款，可在支付订单和积分流水中查看记录。",
    };
  if (result?.settlement_status === "scheduled")
    return {
      terminal: true,
      payable: false,
      title: "支付成功，续期权益已安排",
      description: "续期会员权益将在当前周期结束后按月发放，无需再次付款。",
    };
  if (result?.settlement_status === "credited")
    return {
      terminal: true,
      payable: false,
      title: "支付成功，权益已确认",
      description:
        result.credited_points > 0
          ? `本次已到账 ${result.credited_points.toLocaleString("zh-CN")} 积分，可以开始创作了。`
          : "支付已确认，请在账户中查看权益及发放时间。",
    };
  // A successful payment can still be awaiting credit, even on an expired order.
  if (result?.settlement_status === "pending_credit" || status === "success")
    return {
      terminal: false,
      payable: false,
      title: "支付成功，积分入账中",
      description: "正在同步积分，请稍后刷新到账状态，无需再次付款。",
    };
  if (result?.order_status === "paid")
    return {
      terminal: true,
      payable: false,
      title: "该订单已支付",
      description: "请在订单中核实成功的支付记录，无需再次付款。",
    };
  if (
    ["expired", "cancelled"].includes(result?.order_status || "") ||
    status === "closed"
  )
    return {
      terminal: true,
      payable: false,
      title: "订单已关闭",
      description:
        "该笔支付已关闭。如已付款，可重新核实到账状态；未付款可创建新的订单。",
    };
  if (status === "failed")
    return {
      terminal: true,
      payable: false,
      title: "支付未完成",
      description:
        "该次支付失败。如已扣款，请先核实到账状态，再决定是否重新付款。",
    };
  if (
    result &&
    (result.order_status !== "pending" ||
      result.settlement_status !== "awaiting_payment" ||
      !["pending", "processing"].includes(result.payment_status))
  )
    return {
      terminal: false,
      payable: false,
      title: "暂时无法确认支付状态",
      description: "请重新核实到账状态，避免重复付款。",
    };
  return {
    terminal: false,
    payable: true,
    title: "等待支付完成",
    description: "已经付款？点击下方按钮核实并同步到账状态，无需重复支付。",
  };
}
