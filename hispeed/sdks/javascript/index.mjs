import { createHmac, randomUUID, timingSafeEqual } from 'node:crypto';
import { openAsBlob } from 'node:fs';
import { mkdir, open, rename, unlink } from 'node:fs/promises';
import { basename, dirname, resolve } from 'node:path';

const API_PATH = '/api/open/v1';
const RETRY_STATUS = new Set([429, 502, 503, 504]);
const TERMINAL = new Set(['succeeded', 'failed', 'cancelled']);
const MAX_JSON_BYTES = 8 * 1024 * 1024;
const POLL_AFTER = new WeakMap();

export class ApiError extends Error {
  constructor(message, { statusCode = 0, code = 'REQUEST_FAILED', requestId, retryAfterMs, retryable = false } = {}) {
    super(message);
    this.name = 'ApiError';
    Object.assign(this, { statusCode, code, requestId, retryAfterMs, retryable });
  }
}

export class GenerationError extends Error {
  constructor(task) {
    super(task.error?.message || `Generation ${task.status}`);
    this.name = 'GenerationError';
    this.task = task;
  }
}

export class TimeoutError extends Error {
  constructor(message = 'API request exceeded its deadline') {
    super(message);
    this.name = 'TimeoutError';
  }
}

export class ProtocolError extends Error {
  constructor(message) {
    super(message);
    this.name = 'ProtocolError';
  }
}

function positiveNumber(value, name, allowZero = false) {
  if (!Number.isFinite(value) || (allowZero ? value < 0 : value <= 0)) throw new TypeError(`${name} is invalid`);
  return value;
}

function resourceId(value) {
  if (typeof value !== 'string' || !/^[a-zA-Z0-9._-]{1,150}$/.test(value) || ['.', '..'].includes(value)) {
    throw new TypeError('Invalid resource ID');
  }
  return encodeURIComponent(value);
}

function retryHint(response) {
  const value = response?.headers.get('retry-after');
  if (value != null) {
    if (/^\d+(?:\.\d+)?$/.test(value.trim()) && Number.isFinite(Number(value) * 1000)) return Number(value) * 1000;
    const date = Date.parse(value);
    if (Number.isFinite(date)) return Math.max(0, date - Date.now());
  }
  return undefined;
}

function retryDelay(response, attempt) {
  return retryHint(response) ?? Math.min(500 * 2 ** attempt, 5000);
}

function assertTime(deadline, signal) {
  signal?.throwIfAborted();
  if (performance.now() >= deadline) throw new TimeoutError();
}

async function sleep(ms, deadline, signal) {
  assertTime(deadline, signal);
  const remaining = deadline - performance.now();
  if (ms >= remaining) throw new TimeoutError();
  await new Promise((done, reject) => {
    const finish = () => { signal?.removeEventListener('abort', abort); done(); };
    const timer = setTimeout(finish, ms);
    const abort = () => { clearTimeout(timer); signal.removeEventListener('abort', abort); reject(signal.reason); };
    signal?.addEventListener('abort', abort, { once: true });
    if (signal?.aborted) abort();
  });
}

async function readJson(response) {
  if (!response.body) throw new ProtocolError('The API returned an empty JSON response');
  const reader = response.body.getReader();
  let size = 0;
  const chunks = [];
  try {
    while (true) {
      const part = await reader.read();
      if (part.done) break;
      size += part.value.byteLength;
      if (size > MAX_JSON_BYTES) throw new ProtocolError('JSON response is too large');
      chunks.push(Buffer.from(part.value));
    }
    const data = JSON.parse(Buffer.concat(chunks).toString('utf8'));
    if (data == null || typeof data !== 'object' || Array.isArray(data)) throw new ProtocolError('The API returned an invalid JSON object');
    return data;
  } catch (error) {
    await reader.cancel().catch(() => {});
    if (error instanceof SyntaxError) throw new ProtocolError('The API returned invalid JSON');
    throw error;
  } finally {
    reader.releaseLock();
  }
}

function validateTask(task) {
  if (!task || typeof task.task_id !== 'string' || !['queued', 'running', ...TERMINAL].includes(task.status)) {
    throw new ProtocolError('The API returned an invalid generation');
  }
  resourceId(task.task_id);
  if (task.status === 'succeeded' && !Array.isArray(task.outputs)) throw new ProtocolError('The API returned invalid outputs');
  return task;
}

/** Node.js client. baseUrl may be the service origin or its /api/open/v1 URL. */
export class HiDataClient {
  constructor({ apiKey, baseUrl, timeoutMs = 30_000, maxRetries = 2 }) {
    if (typeof apiKey !== 'string' || !/^[\x21-\x7e]+$/.test(apiKey)) throw new TypeError('apiKey is required');
    if (typeof baseUrl !== 'string' || /[\x00-\x20\x7f%\\]/.test(baseUrl)) throw new TypeError('Invalid baseUrl');
    const parsed = new URL(baseUrl);
    const localhost = /^(localhost|127(?:\.\d{1,3}){3}|\[::1\])$/.test(parsed.hostname);
    if ((parsed.protocol !== 'https:' && !(parsed.protocol === 'http:' && localhost)) || parsed.username || parsed.password || parsed.search || parsed.hash || !['/', API_PATH, `${API_PATH}/`].includes(parsed.pathname)) {
      throw new TypeError('baseUrl must be an HTTPS service origin or /api/open/v1 URL');
    }
    Object.defineProperty(this, 'baseUrl', { value: `${parsed.origin}${API_PATH}`, enumerable: true });
    Object.defineProperty(this, '_origin', { value: parsed.origin });
    this.timeoutMs = positiveNumber(timeoutMs, 'timeoutMs');
    if (!Number.isInteger(maxRetries) || maxRetries < 0 || maxRetries > 10) throw new TypeError('maxRetries must be 0..10');
    this.maxRetries = maxRetries;
    // Credentials must not appear in JSON serialization, logs or object inspection.
    Object.defineProperty(this, '_apiKey', { value: apiKey });
  }

  _url(path) { return `${this.baseUrl}${path}`; }

  _task(task, expectedId) {
    validateTask(task);
    if (expectedId && task.task_id !== expectedId) throw new ProtocolError('The API returned a different task ID');
    const path = `${API_PATH}/generations/${resourceId(task.task_id)}`;
    if (task.status_url != null) {
      const raw = task.status_url;
      if (typeof raw !== 'string' || /[%\\\r\n]/.test(raw)) throw new ProtocolError('Invalid status URL');
      const status = new URL(raw, this.baseUrl);
      if (status.href !== `${new URL(this.baseUrl).origin}${path}`) throw new ProtocolError('The API returned an unexpected status URL');
    }
    for (const output of task.outputs || []) {
      if (!Number.isSafeInteger(output.file_id) || output.file_id <= 0 || this._outputUrl(output) !== `${new URL(this.baseUrl).origin}${path}/outputs/${output.file_id}`) {
        throw new ProtocolError('Output does not match its task and file');
      }
    }
    return task;
  }

  _outputUrl(output) {
    const raw = typeof output === 'string' ? output : output?.url;
    if (typeof raw !== 'string' || /[%\\\r\n]/.test(raw) || !(raw.startsWith('/') || raw.startsWith('https://') || raw.startsWith('http://'))) {
      throw new ProtocolError('Invalid output URL');
    }
    const url = new URL(raw, this.baseUrl);
    const base = new URL(this.baseUrl);
    if (url.origin !== base.origin || url.username || url.password || url.search || url.hash || !/^\/api\/open\/v1\/generations\/[a-zA-Z0-9_-]+\/outputs\/[1-9]\d*$/.test(url.pathname)) {
      throw new ProtocolError('Output URL is outside the configured API');
    }
    if (typeof output === 'object' && output !== null && 'file_id' in output && String(output.file_id) !== url.pathname.split('/').pop()) throw new ProtocolError('Output file ID does not match its URL');
    return url.href;
  }

  async _request(path, { method = 'GET', body, headers = {}, retries = this.maxRetries, deadline = performance.now() + this.timeoutMs, signal, stream = false } = {}) {
    const url = path.startsWith('http') ? path : this._url(path);
    const target = new URL(url);
    if (target.origin !== this._origin || target.username || target.password || target.hash || !target.pathname.startsWith(`${API_PATH}/`)) throw new ProtocolError('Request URL is outside the configured API');
    for (let attempt = 0; ; attempt++) {
      assertTime(deadline, signal);
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(new TimeoutError()), Math.max(1, deadline - performance.now()));
      const abort = () => controller.abort(signal.reason);
      signal?.addEventListener('abort', abort, { once: true });
      let response;
      const cleanup = () => { clearTimeout(timer); signal?.removeEventListener('abort', abort); };
      try {
        response = await fetch(url, { method, body, headers: { Accept: 'application/json', ...headers, Authorization: `Bearer ${this._apiKey}` }, redirect: 'manual', signal: controller.signal });
        if (response.status >= 300 && response.status < 400) {
          await response.body?.cancel();
          throw new ProtocolError('Redirects are refused to protect API credentials');
        }
        const delay = retryDelay(response, attempt);
        if (RETRY_STATUS.has(response.status) && attempt < retries) {
          await response.body?.cancel();
          cleanup();
          await sleep(delay, deadline, signal);
          continue;
        }
        if (response.ok && stream) return { response, cleanup, controller };
        let data;
        try { data = await readJson(response); }
        catch (error) { if (response.ok) throw error; }
        if (!response.ok) {
          const error = data?.error || {};
          throw new ApiError(error.message || `The API returned HTTP ${response.status}`, {
            statusCode: response.status, code: error.code || 'HTTP_ERROR', requestId: error.request_id,
            retryAfterMs: retryHint(response), retryable: error.retryable ?? RETRY_STATUS.has(response.status),
          });
        }
        const hint = retryHint(response);
        if (hint != null) POLL_AFTER.set(data, performance.now() + hint);
        return data;
      } catch (error) {
        if (signal?.aborted) throw signal.reason;
        if (controller.signal.aborted || performance.now() >= deadline) throw new TimeoutError();
        if (!(error instanceof ApiError || error instanceof ProtocolError || error instanceof TimeoutError) && attempt < retries) {
          cleanup();
          await sleep(retryDelay(null, attempt), deadline, signal);
          continue;
        }
        if (error instanceof TypeError && !(error instanceof ApiError)) {
          throw new ApiError('Unable to reach the API', { code: 'NETWORK_ERROR', retryable: true });
        }
        throw error;
      } finally {
        if (!(response?.ok && stream)) cleanup();
      }
    }
  }

  models(options) { return this._request('/models', options); }
  getModel(id, options) { return this._request(`/models/${resourceId(id)}`, options); }
  quote(input, options) {
    return this._request('/quotes', { ...options, method: 'POST', body: JSON.stringify(input), headers: { 'Content-Type': 'application/json' } });
  }
  async generate(input, { idempotencyKey = randomUUID(), signal } = {}) {
    if (typeof idempotencyKey !== 'string' || !/^[A-Za-z0-9][A-Za-z0-9._:-]{7,127}$/.test(idempotencyKey)) throw new TypeError('Invalid idempotencyKey');
    try {
      const task = await this._request('/generations', { method: 'POST', body: JSON.stringify(input), headers: { 'Content-Type': 'application/json', 'Idempotency-Key': idempotencyKey }, signal });
      return this._task(task);
    } catch (error) {
      if (error instanceof ApiError || error instanceof TimeoutError || error instanceof ProtocolError) error.idempotencyKey = idempotencyKey;
      throw error;
    }
  }
  async getGeneration(id, options) { return this._task(await this._request(`/generations/${resourceId(id)}`, options), id); }
  async listGenerations({ limit = 20, offset = 0, model, status, signal } = {}) {
    const query = new URLSearchParams({ limit: String(limit), offset: String(offset) });
    if (model != null) query.set('model', model);
    if (status != null) query.set('status', status);
    const page = await this._request(`/generations?${query}`, { signal });
    if (!Array.isArray(page.items)) throw new ProtocolError('The API returned an invalid generation list');
    for (const task of page.items) this._task(task);
    return page;
  }
  async uploadFile(pathOrBlob, { mimeType, filename, signal } = {}) {
    let blob = pathOrBlob;
    if (typeof pathOrBlob === 'string') {
      const extension = pathOrBlob.split('.').pop().toLowerCase();
      const knownTypes = { png: 'image/png', jpg: 'image/jpeg', jpeg: 'image/jpeg', webp: 'image/webp', gif: 'image/gif', mp3: 'audio/mpeg', wav: 'audio/wav', ogg: 'audio/ogg', m4a: 'audio/mp4', mp4: 'video/mp4', webm: 'video/webm', mov: 'video/quicktime' };
      blob = await openAsBlob(pathOrBlob, { type: mimeType || knownTypes[extension] || 'application/octet-stream' });
      filename ||= basename(pathOrBlob);
    }
    if (!(blob instanceof Blob)) throw new TypeError('uploadFile requires a file path or Blob');
    if (mimeType && blob.type !== mimeType) blob = blob.slice(0, blob.size, mimeType);
    const form = new FormData();
    form.append('file', blob, filename || blob.name || 'upload');
    return this._request('/files', { method: 'POST', body: form, retries: 0, signal });
  }
  async wait(taskOrId, { timeoutMs = 300_000, pollIntervalMs = 2000, signal } = {}) {
    const deadline = performance.now() + positiveNumber(timeoutMs, 'timeoutMs');
    positiveNumber(pollIntervalMs, 'pollIntervalMs', true);
    let task = typeof taskOrId === 'string' ? null : this._task(taskOrId);
    const id = resourceId(typeof taskOrId === 'string' ? taskOrId : task.task_id);
    while (true) {
      assertTime(deadline, signal);
      if (task && TERMINAL.has(task.status)) {
        if (task.status !== 'succeeded') throw new GenerationError(task);
        return task;
      }
      if (task) await sleep(Math.max(pollIntervalMs, (POLL_AFTER.get(task) ?? 0) - performance.now()), deadline, signal);
      // Always build the authenticated URL from the task ID, never status_url.
      task = this._task(await this._request(`/generations/${id}`, { deadline: Math.min(deadline, performance.now() + this.timeoutMs), signal }), decodeURIComponent(id));
    }
  }
  async downloadOutput(outputOrUrl, destination, { signal } = {}) {
    const url = this._outputUrl(outputOrUrl);
    const target = resolve(destination);
    await mkdir(dirname(target), { recursive: true });
    const temporary = `${target}.${randomUUID()}.part`;
    let file, response, cleanup, controller;
    try {
      ({ response, cleanup, controller } = await this._request(url, { retries: 0, stream: true, signal, headers: { Accept: '*/*', 'Accept-Encoding': 'identity' } }));
      if (response.status !== 200 || !response.body || !['identity', null].includes(response.headers.get('content-encoding')?.toLowerCase() ?? null)) throw new ProtocolError('The API returned an incomplete or encoded download');
      file = await open(temporary, 'wx', 0o600);
      let received = 0;
      for await (const chunk of response.body) {
        let offset = 0;
        while (offset < chunk.byteLength) {
          const { bytesWritten } = await file.write(chunk, offset, chunk.byteLength - offset);
          if (!bytesWritten) throw new Error('Unable to write output');
          offset += bytesWritten;
        }
        received += chunk.byteLength;
      }
      const length = response.headers.get('content-length');
      if (!received || (length != null && (!/^\d+$/.test(length) || received !== Number(length)))) throw new ProtocolError('download was empty or truncated');
      await file.sync();
      await file.close();
      file = null;
      signal?.throwIfAborted();
      if (controller.signal.aborted) throw new TimeoutError();
      await rename(temporary, target);
      return target;
    } catch (error) {
      if (signal?.aborted) throw signal.reason;
      if (controller?.signal.aborted) throw new TimeoutError();
      throw error;
    } finally {
      controller?.abort();
      await response?.body?.cancel().catch(() => {});
      cleanup?.();
      await file?.close().catch(() => {});
      await unlink(temporary).catch(error => { if (error.code !== 'ENOENT') throw error; });
    }
  }
  verifyWebhook(rawBody, headers, secret, options) { return verifyWebhook(rawBody, headers, secret, options); }
}

/** Verify Standard Webhooks v1 before parsing JSON. Persist event_id to deduplicate deliveries. */
export function verifyWebhook(rawBody, headers, secret, { toleranceSeconds = 300, now = Date.now() / 1000 } = {}) {
  if (!(rawBody instanceof Uint8Array)) throw new TypeError('Webhook verification requires the original request bytes');
  positiveNumber(toleranceSeconds, 'toleranceSeconds', true);
  if (!Number.isFinite(now)) throw new TypeError('now must be Unix seconds');
  const read = name => {
    if (typeof headers?.get === 'function') return headers.get(name);
    const key = Object.keys(headers || {}).find(key => key.toLowerCase() === name);
    return key ? headers[key] : undefined;
  };
  const id = read('webhook-id'), timestamp = read('webhook-timestamp'), signature = read('webhook-signature');
  if (typeof id !== 'string' || !/^[\x21-\x7e]{1,200}$/.test(id) || typeof timestamp !== 'string' || !/^\d{1,12}$/.test(timestamp) || typeof signature !== 'string' || signature.length > 4096 || Math.abs(now - Number(timestamp)) > toleranceSeconds) {
    throw new ProtocolError('Invalid or expired webhook headers');
  }
  const actuals = signature.split(/\s+/).flatMap(value => {
    const match = /^v1,([A-Za-z0-9+/]{43}=)$/.exec(value);
    return match ? [Buffer.from(match[1], 'base64')] : [];
  });
  const candidates = Array.isArray(secret) ? secret : [secret];
  if (!candidates.length) throw new ProtocolError('A webhook signing secret is required');
  let valid = false;
  for (const candidate of candidates) {
    const encoded = typeof candidate === 'string' && candidate.startsWith('whsec_') ? candidate.slice(6) : '';
    if (!/^[A-Za-z0-9+/]{43}=$/.test(encoded)) throw new ProtocolError('Invalid webhook signing secret');
    const expected = createHmac('sha256', Buffer.from(encoded, 'base64')).update(`${id}.${timestamp}.`).update(rawBody).digest();
    for (const actual of actuals) valid = (actual.length === expected.length && timingSafeEqual(actual, expected)) || valid;
  }
  if (!valid) throw new ProtocolError('Webhook signature does not match');
  let event;
  try { event = JSON.parse(Buffer.from(rawBody).toString('utf8')); }
  catch { throw new ProtocolError('Invalid webhook JSON'); }
  if (!event || Array.isArray(event) || event.event_id !== id) throw new ProtocolError('Webhook event ID does not match');
  return event;
}
