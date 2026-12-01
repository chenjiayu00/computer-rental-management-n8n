import { randomUUID } from 'node:crypto';
import { createServer } from 'node:http';
import { DatabaseSync } from 'node:sqlite';

const db = new DatabaseSync('/home/node/.n8n/reminders.sqlite');
db.exec(`
  PRAGMA journal_mode = WAL;
  PRAGMA busy_timeout = 5000;
  CREATE TABLE IF NOT EXISTS delivery (
    scope TEXT NOT NULL,
    order_no TEXT NOT NULL,
    due_on TEXT NOT NULL,
    reminder_type TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('sending','sent','failed','uncertain')),
    attempt_id TEXT NOT NULL,
    attempts INTEGER NOT NULL,
    updated_at TEXT NOT NULL,
    detail TEXT,
    message_id TEXT,
    PRIMARY KEY (scope, order_no, due_on, reminder_type)
  );
`);

const keyFilter = 'scope = ? AND order_no = ? AND due_on = ? AND reminder_type = ?';
const find = db.prepare(`SELECT status, attempt_id, attempts FROM delivery WHERE ${keyFilter}`);
const expire = db.prepare(`
  UPDATE delivery SET status='uncertain', updated_at=?, detail='结果待核对'
  WHERE ${keyFilter} AND status='sending' AND updated_at<?
`);
const claim = db.prepare(`
  INSERT INTO delivery (scope, order_no, due_on, reminder_type, status, attempt_id, attempts, updated_at)
  VALUES (?, ?, ?, ?, 'sending', ?, 1, ?)
  ON CONFLICT (scope, order_no, due_on, reminder_type) DO UPDATE SET
    status='sending', attempt_id=excluded.attempt_id, attempts=delivery.attempts+1,
    updated_at=excluded.updated_at, detail=NULL, message_id=NULL
  WHERE delivery.status='failed'
    AND (delivery.reminder_type IN ('upcoming','due_today','overdue') OR delivery.updated_at<=?)
  RETURNING status, attempt_id, attempts
`);
const complete = db.prepare(`
  UPDATE delivery SET status=?, updated_at=?, detail=?, message_id=?
  WHERE ${keyFilter} AND attempt_id=? AND status IN ('sending','uncertain')
  RETURNING status, attempt_id, attempts
`);
const datedTypes = new Set(['upcoming', 'due_today', 'overdue']);
const eventTypes = new Set([
  'review', 'order_approved', 'order_shipped', 'return_received', 'return_inspected',
  'ticket_created', 'ticket_overdue', 'batch_intake',
]);
const outcomes = new Set(['sent', 'failed', 'uncertain']);

function keyFields(input) {
  const { scope, order_no: orderNo, due_on: dueOn, reminder_type: reminderType } = input;
  if (!['test', 'live'].includes(scope) || typeof orderNo !== 'string' ||
      !/^[A-Z0-9-]{1,64}$/.test(orderNo) || (!datedTypes.has(reminderType) && !eventTypes.has(reminderType))) {
    throw Object.assign(new Error('提醒标识无效'), { statusCode: 400 });
  }
  if (eventTypes.has(reminderType)) {
    if (dueOn !== undefined && dueOn !== '') {
      throw Object.assign(new Error('业务事件按记录和事件类型去重'), { statusCode: 400 });
    }
    return { scope, order_no: orderNo, due_on: '', reminder_type: reminderType };
  }
  if (typeof dueOn !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(dueOn)) {
    throw Object.assign(new Error('到期日期无效'), { statusCode: 400 });
  }
  const date = new Date(dueOn + 'T00:00:00Z');
  if (!Number.isFinite(date.getTime()) || date.toISOString().slice(0, 10) !== dueOn) {
    throw Object.assign(new Error('到期日期无效'), { statusCode: 400 });
  }
  return { scope, order_no: orderNo, due_on: dueOn, reminder_type: reminderType };
}

async function readObject(request) {
  let length = 0;
  const chunks = [];
  for await (const chunk of request) {
    length += chunk.length;
    if (length > 8192) throw Object.assign(new Error('请求数据过大'), { statusCode: 413 });
    chunks.push(chunk);
  }
  try {
    const value = JSON.parse(Buffer.concat(chunks).toString('utf8'));
    if (value && typeof value === 'object' && !Array.isArray(value)) return value;
  } catch { /* Return a consistent error for invalid JSON. */ }
  throw Object.assign(new Error('请提交 JSON 对象'), { statusCode: 400 });
}

function reply(response, code, body) {
  response.writeHead(code, { 'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store' });
  response.end(JSON.stringify(body));
}

const server = createServer(async (request, response) => {
  try {
    if (request.method === 'GET' && request.url === '/health') return reply(response, 200, { ok: true });
    if (request.method !== 'POST' || !['/claim', '/complete'].includes(request.url)) {
      return reply(response, 404, { error: '接口不存在' });
    }
    const input = await readObject(request);
    const fields = keyFields(input);
    const key = Object.values(fields);
    const now = new Date();
    if (request.url === '/claim') {
      const staleBefore = new Date(now.getTime() - 15 * 60 * 1000);
      expire.run(now.toISOString(), ...key, staleBefore.toISOString());
      const retryBefore = new Date(now.getTime() - 5 * 60 * 1000);
      const owned = claim.get(...key, randomUUID(), now.toISOString(), retryBefore.toISOString());
      return reply(response, 200, { ...fields, ...(owned || find.get(...key)), send: Boolean(owned) });
    }

    if (typeof input.attempt_id !== 'string' || !outcomes.has(input.outcome) ||
        (input.outcome === 'sent' && (typeof input.message_id !== 'string' || !input.message_id))) {
      return reply(response, 400, { error: '发送结果无效' });
    }
    const previous = find.get(...key);
    if (!previous || previous.attempt_id !== input.attempt_id) {
      return reply(response, 409, { error: '发送任务已被其他执行领取' });
    }
    if (previous.status === input.outcome) return reply(response, 200, { ...fields, ...previous });

    const detail = typeof input.detail === 'string' ? input.detail.slice(0, 200) : null;
    const messageId = typeof input.message_id === 'string' ? input.message_id.slice(0, 300) : null;
    const updated = complete.get(input.outcome, now.toISOString(), detail, messageId, ...key, input.attempt_id);
    if (!updated) return reply(response, 409, { error: '发送结果已经确定' });
    return reply(response, 200, { ...fields, ...updated });
  } catch (error) {
    const status = error.statusCode || 500;
    if (status === 500) console.error('Reminder state request failed:', error.name);
    reply(response, status, { error: status === 500 ? '暂时无法记录提醒' : error.message });
  }
});
server.listen(8080, '0.0.0.0', () => console.log('Reminder state API ready'));

