type TaskState = { status: string; task_type?: string };

const hints = new WeakMap<object, number>();

export function retryAfterMilliseconds(value: string | null, now = Date.now()) {
  if (!value?.trim()) return 0;
  const header = value.trim();
  if (/^\d+$/.test(header)) {
    const milliseconds = Number(header) * 1000;
    return Number.isFinite(milliseconds) ? milliseconds : 0;
  }
  const date = Date.parse(header);
  return Number.isFinite(date) ? Math.max(0, date - now) : 0;
}

export function retainPollingHint(task: object, retryAfter: string | null) {
  hints.set(task, retryAfterMilliseconds(retryAfter));
}

export function nextTaskPollDelay(task: TaskState, hidden = false) {
  const normal =
    task.status === "running" && task.task_type?.endsWith("_to_video")
      ? 5000
      : 2000;
  return Math.max(normal, hints.get(task) || 0, hidden ? 10000 : 0);
}
