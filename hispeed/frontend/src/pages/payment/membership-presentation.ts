export type PaymentPlan = {
  code: string;
  name: string;
  description?: string | null;
  monthly_points: number;
  price_amount: string;
  currency: string;
  max_concurrent_tasks?: number;
  features?: {
    total_points?: number;
    duration_months?: number;
    period_days?: number;
    seats?: number;
    membership_tier?: string;
    points_validity?: string;
    storage_limit_gb?: number;
  };
};

const introductions: Record<string, string> = {
  basic:
    "适合个人轻量创作，用于日常图片生成与短视频尝试。按月领取创作积分，灵活安排使用。",
  advanced:
    "适合持续制作内容的创作者，以更充足的积分支持图片与视频的反复打磨和稳定产出。",
  team: "适合多人内容生产，按席位配置套餐价格与积分额度，便于规划团队的创作预算。",
};
const legacyDescription = "会员权益每月发放，当期有效；充值权益有效期两年。";
export function planIntroduction(plan: PaymentPlan) {
  const custom = plan.description?.trim();
  return custom && custom !== legacyDescription
    ? custom
    : introductions[plan.features?.membership_tier || ""] ||
        "按需选择创作积分额度，套餐价格与权益如下。";
}
export const planMonths = (plan: PaymentPlan) =>
  Math.max(1, Number(plan.features?.duration_months) || 1);
export const periodLabel = (months: number) =>
  ({ 1: "月付", 3: "季付", 12: "年付" })[months] || `${months} 个月`;
export const planTitle = (plan: PaymentPlan) =>
  plan.name.replace(/\s*[·・]\s*(月付|季付|年付)\s*$/, "");
export const planTag = (plan: PaymentPlan) =>
  ({ basic: "轻量创作", advanced: "持续创作", team: "团队预算" })[
    plan.features?.membership_tier || ""
  ] || "创作套餐";
export const planTotalPoints = (plan: PaymentPlan) =>
  plan.features?.total_points ?? plan.monthly_points * planMonths(plan);
export function planBenefits(plan: PaymentPlan) {
  const months = planMonths(plan);
  const items = [];
  const storage = plan.features?.storage_limit_gb;
  if (storage) items.push(`${storage}GB 云存储空间（会员有效期内）`);
  if (plan.features?.duration_months) {
    items.push(
      `分 ${months} 个月发放，首月 ${plan.monthly_points.toLocaleString("zh-CN")} 积分`,
    );
    items.push("会员积分当期有效，按月更新");
  } else {
    items.push(`购买获得 ${plan.monthly_points.toLocaleString("zh-CN")} 积分`);
  }
  if (plan.features?.membership_tier === "team")
    items.push(`包含 ${plan.features.seats || 1} 个席位，价格与积分为合计`);
  if (plan.max_concurrent_tasks)
    items.push(`最多同时运行 ${plan.max_concurrent_tasks} 个任务`);
  items.push("可另行充值积分，灵活补充用量");
  return items;
}

/** Compare with the same tier/currency/seat count paid monthly for that period. */
export function planDiscount(plan: PaymentPlan, plans: PaymentPlan[]) {
  const months = planMonths(plan);
  const monthly = plans.find(
    (item) =>
      planMonths(item) === 1 &&
      item.features?.membership_tier === plan.features?.membership_tier &&
      item.currency === plan.currency &&
      item.monthly_points === plan.monthly_points &&
      item.max_concurrent_tasks === plan.max_concurrent_tasks &&
      (item.features?.seats || 1) === (plan.features?.seats || 1),
  );
  if (months <= 1 || !monthly || !plan.features?.membership_tier) return null;
  const originalCents = Math.round(Number(monthly.price_amount) * 100) * months;
  const currentCents = Math.round(Number(plan.price_amount) * 100);
  if (
    !Number.isFinite(originalCents) ||
    !Number.isFinite(currentCents) ||
    originalCents <= 0 ||
    currentCents <= 0 ||
    currentCents >= originalCents
  )
    return null;
  return {
    original: originalCents / 100,
    saving: (originalCents - currentCents) / 100,
    label: `${((currentCents / originalCents) * 10).toFixed(1).replace(/\.0$/, "")} 折`,
  };
}
