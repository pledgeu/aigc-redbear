/** Bound full RGBA undo snapshots to 32 MiB, independent of canvas ratio. */
export const DOODLE_HISTORY_BYTE_BUDGET = 32 * 1024 * 1024;
export function doodleHistoryLimit(width: number, height: number): number {
  if (
    !Number.isSafeInteger(width) ||
    !Number.isSafeInteger(height) ||
    width <= 0 ||
    height <= 0
  )
    throw new RangeError("涂鸦画布尺寸必须是正整数");
  const bytes = width * height * 4;
  if (!Number.isSafeInteger(bytes) || bytes * 2 > DOODLE_HISTORY_BYTE_BUDGET)
    throw new RangeError("涂鸦画布超过撤销历史的内存上限");
  return Math.min(12, Math.floor(DOODLE_HISTORY_BYTE_BUDGET / bytes));
}
