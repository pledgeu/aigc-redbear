type TaskState = { status: string; task_type?: string };

const hints = new WeakMap<object, number>();

// A truncated body may still arrive with a 2xx status. This policy only
// applies to failed reads and never authorizes reissuing a paid request.
export function retryableReadFailure(status: number) {
  return (status >= 200 && status < 300) || status === 408 || status === 429 || status >= 500;
}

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

export function taskPollingHint(task: TaskState) {
  return hints.get(task) || 0;
}

export function nextTaskPollDelay(task: TaskState, hidden = false) {
  const normal =
    task.status === "running" && task.task_type?.endsWith("_to_video")
      ? 5000
      : 2000;
  return Math.max(normal, taskPollingHint(task), hidden ? 10000 : 0);
}
