import assert from 'node:assert/strict';
import { createHmac } from 'node:crypto';
import { mkdtemp, readFile, readdir, rm, writeFile } from 'node:fs/promises';
import { createServer } from 'node:http';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test } from 'node:test';
import { ApiError, GenerationError, HiDataClient, ProtocolError, TimeoutError, verifyWebhook } from '../index.mjs';

const key = 'hd_live_fixture';
const task = (status = 'queued', extras = {}) => ({ task_id: 'task-1', model: 'image-v1', status, outputs: [], ...extras });
const json = (res, value, status = 200, headers = {}) => {
  res.writeHead(status, { 'Content-Type': 'application/json', ...headers });
  res.end(JSON.stringify(value));
};
async function body(req) { const chunks = []; for await (const chunk of req) chunks.push(chunk); return Buffer.concat(chunks); }
async function fixture(t, handler, options = {}) {
  const requests = [];
  const server = createServer(async (req, res) => {
    requests.push({ url: req.url, headers: req.headers });
    try { await handler(req, res); }
    catch (error) { if (!res.headersSent) json(res, { error: { message: String(error) } }, 500); else res.destroy(); }
  });
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  t.after(() => new Promise(resolve => { server.closeAllConnections(); server.close(resolve); }));
  const baseUrl = `http://127.0.0.1:${server.address().port}`;
  return { client: new HiDataClient({ apiKey: key, baseUrl, ...options }), requests, baseUrl };
}

test('catalogue, encoded filters, quote, upload and download use one authenticated origin', async t => {
  const temp = await mkdtemp(join(tmpdir(), 'hidata-sdk-'));
  t.after(() => rm(temp, { recursive: true, force: true }));
  const image = Buffer.from('fixture image bytes');
  const { client, requests } = await fixture(t, async (req, res) => {
    assert.equal(req.headers.authorization, `Bearer ${key}`);
    if (req.url === '/api/open/v1/models') return json(res, { items: [{ id: 'image-v1' }] });
    if (req.url === '/api/open/v1/models/image-v1') return json(res, { id: 'image-v1', future_field: true });
    if (req.url === '/api/open/v1/quotes') {
      assert.deepEqual(JSON.parse(await body(req)), { model: 'image-v1', prompt: '你好', max_points: 12 });
      return json(res, { quoted_points: 12, expires_at: '2026-12-03T00:00:00Z' });
    }
    if (req.url.startsWith('/api/open/v1/generations?')) {
      assert.equal(new URL(req.url, 'http://x').searchParams.get('model'), 'image v1&x');
      return json(res, { items: [], total: 0 });
    }
    if (req.url === '/api/open/v1/files') {
      assert.match(req.headers['content-type'], /^multipart\/form-data; boundary=/);
      const uploaded = (await body(req)).toString();
      assert.match(uploaded, /filename="first.png"/);
      assert.match(uploaded, /Content-Type: image\/png/i);
      assert.match(uploaded, /fixture image bytes/);
      return json(res, { file_id: 1, type: 'image' });
    }
    if (req.url === '/api/open/v1/generations/task-1/outputs/1') {
      res.writeHead(200, { 'Content-Type': 'image/png', 'Content-Length': image.length });
      return res.end(image);
    }
    json(res, {}, 404);
  });
  assert.deepEqual(await client.models(), { items: [{ id: 'image-v1' }] });
  assert.equal((await client.getModel('image-v1')).future_field, true);
  assert.equal((await client.quote({ model: 'image-v1', prompt: '你好', max_points: 12 })).quoted_points, 12);
  await client.listGenerations({ model: 'image v1&x', status: 'succeeded', offset: 1 });
  const firstFrame = join(temp, 'first.png');
  await writeFile(firstFrame, image);
  assert.equal((await client.uploadFile(firstFrame)).file_id, 1);
  const output = join(temp, 'result.png');
  assert.equal(await client.downloadOutput({ url: '/api/open/v1/generations/task-1/outputs/1' }, output), output);
  assert.deepEqual(await readFile(output), image);
  assert.equal(requests.length, 6);
  assert.ok(!JSON.stringify(client).includes(key));
});

test('generate retries preserve exact JSON and idempotency key after connection loss and 503', async t => {
  const received = [];
  const { client } = await fixture(t, async (req, res) => {
    received.push({ key: req.headers['idempotency-key'], body: (await body(req)).toString() });
    if (received.length === 1) return req.socket.destroy();
    if (received.length === 2) return json(res, { error: { code: 'BUSY' } }, 503, { 'Retry-After': '0' });
    json(res, task(), 202);
  });
  const input = { model: 'image-v1', prompt: '中文', input_files: [{ file_id: 1, role: 'first_frame' }], max_points: 20 };
  assert.equal((await client.generate(input)).task_id, 'task-1');
  assert.equal(received.length, 3);
  assert.equal(new Set(received.map(x => x.key)).size, 1);
  assert.match(received[0].key, /^[a-f0-9-]{36}$/);
  assert.deepEqual(received.map(x => x.body), Array(3).fill(JSON.stringify(input)));
});

test('429 honors Retry-After and permanent errors carry stable diagnostics', async t => {
  let calls = 0;
  const { client } = await fixture(t, async (req, res) => {
    calls++;
    if (calls === 1) return json(res, {}, 429, { 'Retry-After': '0' });
    if (calls === 2) return json(res, { items: [] });
    json(res, { error: { code: 'MODEL_DISABLED', message: '模型不可用', request_id: 'req-fixture', retryable: false } }, 422);
  });
  await client.models();
  await assert.rejects(client.models(), error => error instanceof ApiError && error.statusCode === 422 && error.code === 'MODEL_DISABLED' && error.requestId === 'req-fixture');
  assert.equal(calls, 3);
});

test('HTTP-date Retry-After cannot extend the deadline and upload is never retried', async t => {
  let calls = 0;
  const { client } = await fixture(t, async (req, res) => {
    calls++;
    if (req.url.endsWith('/files')) { await body(req); return json(res, {}, 503, { 'Retry-After': '0' }); }
    json(res, {}, 429, { 'Retry-After': new Date(Date.now() + 10_000).toUTCString() });
  }, { timeoutMs: 100 });
  await assert.rejects(client.models(), TimeoutError);
  assert.equal(calls, 1);
  await assert.rejects(client.uploadFile(new Blob(['bytes'], { type: 'image/png' })), error => error instanceof ApiError && error.statusCode === 503);
  assert.equal(calls, 2);
});

test('wait follows task ID and returns all outputs, failures retain task', async t => {
  let calls = 0;
  const { client, requests } = await fixture(t, async (_req, res) => {
    calls++;
    json(res, task(calls === 1 ? 'running' : 'succeeded', { status_url: '/api/open/v1/generations/task-1', outputs: calls === 1 ? [] : [1, 2].map(file_id => ({ file_id, type: 'image', url: `/api/open/v1/generations/task-1/outputs/${file_id}` })) }));
  });
  const result = await client.wait(task(), { pollIntervalMs: 1 });
  assert.equal(result.outputs.length, 2);
  assert.ok(requests.every(x => x.url === '/api/open/v1/generations/task-1'));
  for (const status of ['failed', 'cancelled']) await assert.rejects(client.wait(task(status)), error => error instanceof GenerationError && error.task.status === status);
});

test('wait total deadline includes HTTP response, retry delay and poll delay', async t => {
  const { client } = await fixture(t, async (_req, res) => {
    await new Promise(resolve => setTimeout(resolve, 500));
    if (!res.destroyed) json(res, task('running'));
  }, { timeoutMs: 5000 });
  const started = performance.now();
  await assert.rejects(client.wait('task-1', { timeoutMs: 80, pollIntervalMs: 1 }), TimeoutError);
  assert.ok(performance.now() - started < 450);
  const quick = await fixture(t, async (_req, res) => json(res, task('running')));
  await assert.rejects(quick.client.wait('task-1', { timeoutMs: 20, pollIntervalMs: 1000 }), TimeoutError);
});

test('caller AbortSignal interrupts polling', async t => {
  const { client } = await fixture(t, async (_req, res) => json(res, task('running')));
  const controller = new AbortController();
  const reason = new Error('stop locally');
  const waiting = client.wait('task-1', { pollIntervalMs: 5000, signal: controller.signal });
  setTimeout(() => controller.abort(reason), 20);
  await assert.rejects(waiting, error => error === reason);
});

test('wait honors successful submission and polling Retry-After hints', async t => {
  let calls = 0;
  const { client } = await fixture(t, async (_req, res) => {
    calls++;
    json(res, task(), 202, { 'Retry-After': '60' });
  });
  const accepted = await client.generate({ model: 'image-v1', prompt: 'fixture' });
  await assert.rejects(client.wait(accepted, { timeoutMs: 30, pollIntervalMs: 1 }), TimeoutError);
  assert.equal(calls, 1);
  const polling = await fixture(t, async (_req, res) => json(res, task('running'), 200, { 'Retry-After': '60' }));
  await assert.rejects(polling.client.wait('task-1', { timeoutMs: 30, pollIntervalMs: 1 }), TimeoutError);
  assert.equal(polling.requests.length, 1);
});

test('unsafe URLs, resource IDs and redirects never send credentials to another endpoint', async t => {
  let leaked = 0;
  const foreign = await fixture(t, async (_req, res) => { leaked++; json(res, {}); });
  const { client, requests } = await fixture(t, async (_req, res) => { res.writeHead(307, { Location: `${foreign.baseUrl}/steal` }); res.end(); });
  await assert.rejects(client.models(), ProtocolError);
  await assert.rejects(client._request(`${foreign.baseUrl}/api/open/v1/models`), ProtocolError);
  await assert.rejects(client.wait(task('queued', { status_url: `${foreign.baseUrl}/steal` })), ProtocolError);
  await assert.rejects(client.wait(task('succeeded', { outputs: [{ file_id: 1, url: `${foreign.baseUrl}/api/open/v1/generations/task-1/outputs/1` }] })), ProtocolError);
  for (const raw of [`${foreign.baseUrl}/api/open/v1/generations/task-1/outputs/1`, '/api/open/v1/generations/x/../outputs/1', '/api/open/v1/generations/%2e%2e/outputs/1', '//untrusted.example/api/open/v1/generations/task-1/outputs/1', '/api/open/v1/generations/task-1/outputs/1?key=abc', '/api/developers/applications/x']) {
    await assert.rejects(client.downloadOutput(raw, '/tmp/never-created-hidata'), ProtocolError);
  }
  await assert.rejects(client.getGeneration('../keys'), TypeError);
  await assert.rejects(client.generate({ model: 'image-v1', prompt: 'test' }, { idempotencyKey: 'aaaaaaaa!' }), TypeError);
  assert.equal(leaked, 0);
  assert.equal(requests.length, 1);
  for (const baseUrl of ['http://example.com', 'https://a.example/extra', 'https://user:pass@a.example', 'https://a.example?key=x']) assert.throws(() => new HiDataClient({ apiKey: key, baseUrl }), TypeError);
});

test('truncated or timed out download preserves existing file and removes temporary file', async t => {
  const temp = await mkdtemp(join(tmpdir(), 'hidata-download-'));
  t.after(() => rm(temp, { recursive: true, force: true }));
  const target = join(temp, 'old.png');
  await writeFile(target, 'original');
  const { client } = await fixture(t, async (_req, res) => {
    res.writeHead(200, { 'Content-Length': '100' });
    res.write('short');
    setTimeout(() => res.destroy(), 10);
  });
  await assert.rejects(client.downloadOutput('/api/open/v1/generations/task-1/outputs/1', target));
  assert.equal(await readFile(target, 'utf8'), 'original');
  assert.deepEqual(await readdir(temp), ['old.png']);
  const slow = await fixture(t, async (_req, res) => { res.writeHead(200); res.write('bytes'); }, { timeoutMs: 50 });
  await assert.rejects(slow.client.downloadOutput('/api/open/v1/generations/task-1/outputs/1', target), TimeoutError);
  assert.equal(await readFile(target, 'utf8'), 'original');
  assert.deepEqual(await readdir(temp), ['old.png']);
});

test('invalid JSON and wrong task identity fail clearly', async t => {
  const { client } = await fixture(t, async (req, res) => {
    if (req.url.endsWith('/models')) { res.end('not json'); return; }
    json(res, task('running', { task_id: 'wrong-task' }));
  });
  await assert.rejects(client.models(), ProtocolError);
  await assert.rejects(client.wait('task-1'), ProtocolError);
});

test('empty, partial and encoded downloads preserve an existing result', async t => {
  const temp = await mkdtemp(join(tmpdir(), 'hidata-empty-'));
  t.after(() => rm(temp, { recursive: true, force: true }));
  const target = join(temp, 'result.png');
  await writeFile(target, 'original');
  const { client } = await fixture(t, async (_req, res) => { res.writeHead(200, { 'Content-Length': '0' }); res.end(); });
  await assert.rejects(client.downloadOutput('/api/open/v1/generations/task-1/outputs/1', target), ProtocolError);
  const partial = await fixture(t, async (_req, res) => { res.writeHead(206, { 'Content-Range': 'bytes 0-1/4' }); res.end('ab'); });
  await assert.rejects(partial.client.downloadOutput('/api/open/v1/generations/task-1/outputs/1', target), ProtocolError);
  const encoded = await fixture(t, async (_req, res) => { res.writeHead(200, { 'Content-Encoding': 'gzip' }); res.end('not gzip'); });
  await assert.rejects(encoded.client.downloadOutput('/api/open/v1/generations/task-1/outputs/1', target), ProtocolError);
  assert.equal(await readFile(target, 'utf8'), 'original');
  assert.deepEqual(await readdir(temp), ['result.png']);
});

test('webhook fixed vector, multiple signatures, raw body and clock skew', () => {
  const body = Buffer.from('{"event_id":"evt_fixture","type":"generation.succeeded","data":{"task_id":"task-1","text":"中文"}}');
  const secret = `whsec_${Buffer.from(Array.from({ length: 32 }, (_, i) => i)).toString('base64')}`;
  const headers = { 'webhook-id': 'evt_fixture', 'webhook-timestamp': '1796256000' };
  const signature = createHmac('sha256', Buffer.from(secret.slice(6), 'base64')).update('evt_fixture.1796256000.').update(body).digest('base64');
  headers['webhook-signature'] = `v2,ignored v1,${Buffer.alloc(32).toString('base64')} v1,${signature}`;
  assert.equal(verifyWebhook(body, headers, secret, { now: 1796256000 }).event_id, 'evt_fixture');
  assert.equal(verifyWebhook(body, headers, [`whsec_${Buffer.alloc(32).toString('base64')}`, secret], { now: 1796256000 }).event_id, 'evt_fixture');
  assert.equal(signature, '4y6/QB7Hf/IEELqgYlyMXGvBdlegjPwIvQx/olpendE=');
  assert.equal(verifyWebhook(body, new Headers(headers), secret, { now: 1796256300 }).type, 'generation.succeeded');
  assert.throws(() => verifyWebhook(Buffer.concat([body, Buffer.from(' ')]), headers, secret, { now: 1796256000 }), ProtocolError);
  assert.throws(() => verifyWebhook(body, headers, secret, { now: 1796256301 }), ProtocolError);
  assert.throws(() => verifyWebhook(body, headers, secret, { now: 1796255699 }), ProtocolError);
  assert.throws(() => verifyWebhook(body.toString(), headers, secret, { now: 1796256000 }), TypeError);
  assert.throws(() => verifyWebhook(body, { ...headers, 'webhook-id': 'other' }, secret, { now: 1796256000 }), ProtocolError);
  assert.throws(() => verifyWebhook(body, headers, 'whsec_invalid', { now: 1796256000 }), ProtocolError);
});
