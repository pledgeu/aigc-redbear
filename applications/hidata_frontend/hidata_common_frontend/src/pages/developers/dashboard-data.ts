/** Presentation helpers; dates and usage amounts always come from the API. */
export function latestModels<
  T extends { id: string; published_at?: string | null },
>(models: T[]) {
  const timestamp = (value?: string | null) => {
    const parsed = value ? Date.parse(value) : NaN;
    return Number.isFinite(parsed) ? parsed : -1;
  };
  return models
    .map((model, index) => ({ model, index }))
    .sort(
      (a, b) =>
        timestamp(b.model.published_at) - timestamp(a.model.published_at) ||
        a.index - b.index,
    )
    .map((item) => item.model);
}

export const usageColors = [
  "#6254d9",
  "#1784ed",
  "#f4b400",
  "#f28b16",
  "#27b777",
  "#e35169",
  "#9b8dde",
  "#1bb4bd",
  "#92929c",
];
export type UsageMetric = "request_count" | "charged_points";
type Series = { model: string; request_count: number; charged_points?: number };
export function usageStacks(
  rows: Series[],
  series: string[],
  metric: UsageMetric,
) {
  let total = 0;
  return series.map((model, index) => {
    const value = Math.max(
      0,
      Number(rows.find((row) => row.model === model)?.[metric] || 0),
    );
    const item = {
      model,
      value,
      start: total,
      color: usageColors[index % usageColors.length]!,
    };
    total += value;
    return item;
  });
}

export function usageAxis(maximum: number) {
  if (maximum <= 4) return 4;
  const power = 10 ** Math.floor(Math.log10(maximum));
  return Math.ceil(maximum / power) * power;
}
