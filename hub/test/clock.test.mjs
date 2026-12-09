import test from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { createApp } from '../src/app.js';
import { MemoryStore } from '../src/store.js';
import { createClock, localTime, withinHours, parseHours } from '../src/clock.js';
import { loadSeed } from '../src/seed.js';

const ADMIN = 'a'.repeat(40);

async function start(t, clock) {
  const server = http.createServer(createApp(new MemoryStore(), { adminToken: ADMIN, clock }));
  await new Promise((r) => server.listen(0, '127.0.0.1', r));
  const base = `http://127.0.0.1:${server.address().port}`;
  const call = async (method, p, token, body) => {
    const r = await fetch(base + p, { method, headers: { 'content-type': 'application/json', ...(token ? { 'x-qca2a-token': token } : {}) }, body: body ? JSON.stringify(body) : undefined });
    return { status: r.status, body: await r.json() };
  };
  t.after(() => server.close()); // also on a failed assertion, or the run never exits
  return { call };
}

test('clock: set and advance move time, and time keeps running afterwards', () => {
  let real = Date.parse('2026-12-08T00:00:00Z');
  const clock = createClock({ controllable: true, real: () => real });
  clock.set('2027-01-01T12:00:00Z');
  assert.equal(clock.iso(), '2027-01-01T12:00:00.000Z');
  clock.advance(8 * 3_600_000);
  assert.equal(clock.iso(), '2027-01-01T20:00:00.000Z');
  real += 5000;
  assert.equal(clock.iso(), '2027-01-01T20:00:05.000Z');
  clock.reset();
  assert.equal(clock.now(), real);
});

test('clock: a default clock cannot be moved', () => {
  const clock = createClock();
  assert.throws(() => clock.set('2027-01-01T00:00:00Z'), /not controllable/);
  assert.throws(() => clock.advance(1000), /not controllable/);
});

test('working hours: zones, wrap past midnight, malformed input', () => {
  const at = Date.parse('2026-12-08T17:30:00Z'); // 09:30 Los Angeles, 01:30 next day Shanghai
  assert.equal(localTime(at, 'America/Los_Angeles').hhmm, '09:30');
  assert.equal(localTime(at, 'Asia/Shanghai').hhmm, '01:30');
  assert.equal(withinHours(at, 'America/Los_Angeles', '09:00-18:00'), true);
  assert.equal(withinHours(at, 'Asia/Shanghai', '09:00-18:00'), false);
  assert.equal(withinHours(at, 'Asia/Shanghai', '22:00-06:00'), true, 'night shift wraps');
  assert.equal(parseHours('9-18'), null);
  assert.equal(withinHours(at, 'UTC', 'whenever'), false);
});

test('presence follows the hub clock per time zone', async (t) => {
  const clock = createClock({ controllable: true });
  const { call } = await start(t, clock);
  const ws = (await call('POST', '/admin/workspaces', ADMIN, { name: 'Team' })).body;
  const inv = (await call('POST', '/admin/invites', ADMIN, { workspace: ws.id, uses: 4 })).body.invite;
  const alice = (await call('POST', '/join', null, { invite: inv, name: 'Alice', tz: 'America/Los_Angeles' })).body.token;
  await call('POST', '/join', null, { invite: inv, name: 'Bo', tz: 'Asia/Shanghai' });
  const kai = (await call('POST', '/join', null, { invite: inv, name: 'Kai' })).body.token;
  assert.equal((await call('POST', '/me/profile', kai, { tz: 'Europe/Berlin', hours: '10:00-19:00' })).status, 200);
  assert.equal((await call('POST', '/me/profile', kai, { tz: 'Mars/Olympus' })).status, 400);
  assert.equal((await call('POST', '/join', null, { invite: inv, name: 'Zed', hours: 'late' })).status, 400);

  const online = async () => Object.fromEntries((await call('GET', `/ws/${ws.id}/members`, alice)).body.members.map((m) => [m.name, m.online]));

  // 18:00 UTC Tuesday: 10:00 Los Angeles, 02:00 Shanghai, 19:00 Berlin.
  assert.equal((await call('POST', '/admin/clock', ADMIN, { set: '2026-12-08T18:00:00Z' })).status, 200);
  assert.deepEqual(await online(), { Alice: true, Bo: false, Kai: false });

  // Eight hours later: 18:00 Los Angeles, 10:00 Shanghai, 03:00 Berlin.
  const moved = await call('POST', '/admin/clock', ADMIN, { advanceMinutes: 480 });
  assert.equal(moved.body.virtual, true);
  assert.deepEqual(await online(), { Alice: false, Bo: true, Kai: false });

  const c = await call('GET', '/clock');
  assert.match(c.body.now, /^2026-12-09T02:00/);
  assert.equal((await call('POST', '/admin/clock', null, { reset: true })).status, 401, 'moving the clock needs the admin token');
});

test('timestamps come from the hub clock', async (t) => {
  const clock = createClock({ controllable: true });
  const { call } = await start(t, clock);
  const ws = (await call('POST', '/admin/workspaces', ADMIN, { name: 'Team' })).body;
  const inv = (await call('POST', '/admin/invites', ADMIN, { workspace: ws.id })).body.invite;
  const tok = (await call('POST', '/join', null, { invite: inv, name: 'Alice' })).body.token;
  await call('POST', '/admin/clock', ADMIN, { set: '2030-05-05T05:00:00Z' });
  const post = (await call('POST', `/ws/${ws.id}/posts`, tok, { type: 'note', title: 'hello' })).body;
  assert.match(post.createdAt, /^2030-05-05T05:00/);
  const invite = (await call('POST', '/admin/invites', ADMIN, { workspace: ws.id, days: 1 })).body;
  assert.match(invite.expiresAt, /^2030-05-06T05:00/);
});

test('without demo mode the clock route does not exist', async (t) => {
  const { call } = await start(t, createClock());
  assert.equal((await call('POST', '/admin/clock', ADMIN, { advanceMinutes: 60 })).status, 404);
  assert.equal((await call('GET', '/clock')).body.virtual, false);
});

test('seeding: fixed identities work on a memory store and are refused elsewhere', async (t) => {
  const file = path.join(fs.mkdtempSync(path.join(os.tmpdir(), 'seed-')), 'seed.json');
  const token = `qca.m_alice.${'s'.repeat(24)}`;
  fs.writeFileSync(file, JSON.stringify({ workspaces: [{ id: 'ws_demo', name: 'Demo' }], members: [{ id: 'm_alice', name: 'Alice', token, tz: 'Asia/Tokyo', workspaces: ['ws_demo'] }] }));
  const store = new MemoryStore();
  const clock = createClock();
  await assert.rejects(loadSeed(store, file, { memory: false, clock }), /STORE=memory/);
  await loadSeed(store, file, { memory: true, clock });
  const server = http.createServer(createApp(store, { adminToken: ADMIN, clock }));
  t.after(() => server.close());
  await new Promise((r) => server.listen(0, '127.0.0.1', r));
  const r = await fetch(`http://127.0.0.1:${server.address().port}/ws/ws_demo/members`, { headers: { 'x-qca2a-token': token } });
  const body = await r.json();
  assert.equal(body.members[0].tz, 'Asia/Tokyo');
});

test('a demo clock is put back where an earlier process left it', () => {
  const real = () => Date.parse('2026-12-08T00:00:00Z');
  const first = createClock({ controllable: true, real });
  first.set('2026-12-09T06:00:00Z');
  const second = createClock({ controllable: true, real });
  second.restore(first.offsetMs);
  assert.equal(second.iso(), '2026-12-09T06:00:00.000Z');
  const fixed = createClock({ real });
  fixed.restore(first.offsetMs);
  assert.equal(fixed.iso(), '2026-12-08T00:00:00.000Z');
});

test('the overview gives the console the hub time and presence, to the admin only', async (t) => {
  const clock = createClock({ controllable: true });
  const { call } = await start(t, clock);
  const ws = (await call('POST', '/admin/workspaces', ADMIN, { name: 'Team' })).body;
  const inv = (await call('POST', '/admin/invites', ADMIN, { workspace: ws.id, uses: 2 })).body.invite;
  const alice = (await call('POST', '/join', null, { invite: inv, name: 'Alice', tz: 'America/Los_Angeles' })).body.token;
  await call('POST', '/admin/clock', ADMIN, { set: '2026-12-08T18:00:00Z' });
  const out = (await call('GET', `/admin/overview?workspace=${ws.id}`, ADMIN)).body;
  assert.equal(out.virtual, true);
  assert.ok(out.now.startsWith('2026-12-08T18:00'));
  assert.deepEqual(out.members.map((m) => [m.name, m.localTime, m.online, m.liaison]), [['Alice', '10:00', true, false]]);
  assert.notEqual((await call('GET', `/admin/overview?workspace=${ws.id}`, alice)).status, 200);
});
