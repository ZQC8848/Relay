// HTTP API of the hub. createApp(store, { adminToken }) returns a Node request handler.
//
// Auth: members send `X-QCA2A-Token: qca.<memberId>.<secret>`; only a SHA-256 of the
// secret is stored. Every /ws/:id route checks that the member belongs to that workspace.
// /admin routes take the single admin token (the hub owner).
//
//   GET  /health
//   GET  /clock                      the hub's current time; `virtual` when it has been moved
//   POST /join                       { invite, name }  -> member token (or adds a workspace to the caller)
//   GET  /me
//   POST /me/profile                 { tz, hours }  IANA zone and 'HH:MM-HH:MM' working hours
//   GET  /ws/:id/members             members with local time and scheduled presence
//   GET  /ws/:id/inbox[?mark=1]      unread posts; `fresh` = created since the last marked check
//   GET  /ws/:id/posts[?limit=]      recent posts with read receipts
//   POST /ws/:id/posts               { type, title, body, links, to: [member names] }
//   GET  /ws/:id/posts/:pid
//   POST /ws/:id/posts/:pid/read
//   GET  /admin/workspaces
//   POST /admin/workspaces           { name }
//   POST /admin/invites              { workspace, uses, days }
//   POST /admin/revoke               { member }
//   POST /admin/clock                { set: iso } | { advanceMinutes: n } | { reset: true }   (DEMO_CLOCK=1 only)
//
// A2A gateway (see a2a/gateway.js). A Liaison authenticates with its own credential,
// `qcl.<memberId>.<secret>`, which is good for the gateway and the Liaison routes only.
//
//   GET  /a2a/:ws/:member/.well-known/agent-card.json
//   POST /a2a/:ws/:member            JSON-RPC: SendMessage, SendStreamingMessage, GetTask, CancelTask
//   GET  /ws/:id/liaisons            who has a Liaison, and where its card is
//   PUT  /ws/:id/liaison/card        { description, skills }  what the caller's own Liaison says about itself
//   POST /ws/:id/sessions            { session, turns }  the caller's own work history, relayed to their Liaison (person only)
//   POST /me/acl                     { mode: workspace|allowlist|closed, allow: [member names] }   (person only)
//   GET  /ws/:id/tasks[?unseen=1&mark=1]  the caller's own questions and their answers   (person only)
//   GET  /ws/:id/approvals           requests waiting for the caller's decision          (person only)
//   POST /ws/:id/approvals/:taskId   { decision: approve|deny, rule?: propose|confirm, proposal? }   (person only)
//   GET  /ws/:id/policy              the caller's disclosure policy: preset and standing rules     (person only)
//   PUT  /ws/:id/policy              { preset: open|default|strict }                               (person only)
//   DELETE /ws/:id/policy/rules/:id  remove a standing rule                                         (person only)
//   POST /discord/interactions       Discord's button clicks; authenticated by Discord's signature
//   POST /admin/discord              { workspace, member, channelId, userId? }  where a member is asked
//   POST /admin/digest               push approval requests their owners have not been shown yet
//   POST /admin/liaisons             { workspace, member, url, rotate }  -> Liaison token, shown once
//   POST /admin/sweep                expire approvals, retry unreachable Liaisons
//   POST /admin/tick                 run the scheduled jobs that are due on the hub clock (scheduler.js)
//   GET  /ws/:id/ledger[?pending=1]  approved decisions; with pending, the caller's own proposals (person only)
//   POST /ws/:id/ledger              { text, why?, commit?, supersedes? }  the caller's own entry       (person only)
//   POST /ws/:id/ledger/:entry       { decision: approve|reject }  a proposal by the caller's Liaison  (person only)
//   GET  /ws/:id/handoffs            published handoffs, and the caller's own held ones
//   POST /ws/:id/handoffs/:id        { decision: publish|discard }                                    (person only)
//   GET  /ws/:id/briefing[?now=1]    the caller's last start-of-day briefing, or one composed now      (person only)
//   GET  /admin/audit?workspace=&after=&limit=
//   GET  /admin/overview?workspace=  the hub's time, each member's local time and presence (read-only)

import crypto from 'node:crypto';
import { createClock, localTime, parseHours, validTimeZone, withinHours } from './clock.js';
import { createAudit } from './audit.js';
import { createTasks } from './tasks.js';
import { createGateway } from './a2a/gateway.js';
import { PRESETS, createPolicies } from './policy.js';
import { createDiscord } from './discord.js';
import { createLedger, LedgerError } from './ledger.js';
import { createScheduler } from './scheduler.js';
import { createLiaisonClient, createLiaisonPoster } from './a2a/liaison_client.js';
import { redactText } from './pipeline/redact.js';
import { screenText } from './pipeline/screen.js';
import { AGENT_CARD_PATH, checkCardFields, gatewayPath } from './a2a/cards.js';
import { Err, RpcError, rpcError } from './a2a/protocol.js';

const POST_TYPES = ['note', 'decision', 'task', 'notice'];
const MAX_BODY = 256 * 1024;
const DEFAULT_TZ = 'UTC';
const DEFAULT_HOURS = '09:00-18:00';

// Options beyond the admin token: `publicUrl` (the hub's own address, used in Agent Cards),
// `pipelineOff` (stage names to skip), `limits`, `rateLimit`, `approvalTtlHours`,
// `sendToLiaison` and `postToLiaison` (replace the HTTP clients in tests) and `auditLog`
// (where audit lines go). `discord` is { botToken, publicKey, fetchImpl }: without a bot
// token nothing is sent, without a public key the interactions route does not exist.
export function createApp(store, { adminToken, clock = createClock(), publicUrl, pipelineOff = [], limits, rateLimit, approvalTtlHours, sendToLiaison = createLiaisonClient(), postToLiaison = createLiaisonPoster(), auditLog, discord: discordConfig = {} }) {
  if (!adminToken || adminToken.length < 32) throw new Error('adminToken missing or shorter than 32 chars');
  const now = () => clock.iso();
  const audit = createAudit(store, clock, auditLog ? { log: auditLog } : {});
  const tasks = createTasks(store, clock);
  const config = { pipelineOff, limits, rateLimit, ...(approvalTtlHours ? { approvalTtlHours } : {}) };
  const policies = createPolicies(store, clock);
  const discord = createDiscord({ store, audit, ...discordConfig });
  const gateway = createGateway({ store, clock, audit, tasks, config, sendToLiaison, policies, notify: discord.notify });
  const ledger = createLedger(store, clock, audit);
  const scheduler = createScheduler({ store, clock, audit, gateway, ledger, policies, postToLiaison, notify: discord.notify });
  const baseUrl = (req) => publicUrl || `${req.headers['x-forwarded-proto'] || 'http'}://${req.headers.host}`;

  return async function handler(req, res) {
    try {
      const url = new URL(req.url, 'http://hub');
      const seg = url.pathname.split('/').filter(Boolean);
      const key = `${req.method} /${seg.join('/')}`;

      if (key === 'GET /health') return send(res, 200, { ok: true });
      if (key === 'GET /clock') return send(res, 200, { now: now(), virtual: clock.offsetMs !== 0 });

      if (seg[0] === 'admin') {
        if (!safeEqual(bearer(req), adminToken)) throw new HttpError(401, 'admin token required');
        return send(res, 200, await admin(key, req, url));
      }
      if (key === 'POST /join') return send(res, 200, await join(req));
      if (key === 'POST /discord/interactions') {
        // No member token here: the caller is Discord, and its signature is the credential.
        if (!discord.canReceive) throw new HttpError(404, 'not found');
        const raw = await readRaw(req);
        if (!discord.verify(raw, req.headers['x-signature-ed25519'], req.headers['x-signature-timestamp'])) throw new HttpError(401, 'invalid request signature');
        let body;
        try {
          body = JSON.parse(raw);
        } catch {
          throw new HttpError(400, 'body is not valid JSON');
        }
        return send(res, 200, await discord.interaction(body, { approvals: gateway.approvals, tasks }));
      }

      const me = await authenticate(req);
      if (!me) throw new HttpError(401, 'invalid or revoked token');
      if (seg[0] === 'a2a' && seg[1] && seg[2]) {
        const ws = await store.get(`workspaces/${seg[1]}`);
        if (!ws || !ws.members?.[me.id]) throw new HttpError(403, 'not a member of this workspace');
        const tail = `/${seg.slice(3).join('/')}`;
        if (req.method === 'GET' && tail === AGENT_CARD_PATH) {
          const card = await gateway.card({ ws, wsId: seg[1], memberId: seg[2], publicUrl: baseUrl(req) });
          if (!card) throw new HttpError(404, 'no Liaison registered for this member');
          return send(res, 200, card);
        }
        if (req.method === 'POST' && seg.length === 3) {
          let body;
          try {
            body = await readJson(req);
          } catch (e) {
            if (e instanceof HttpError && e.status === 400) return send(res, 200, rpcError(null, new RpcError(Err.PARSE)));
            throw e;
          }
          return gateway.rpc(res, body, { me, ws, wsId: seg[1], targetId: seg[2] });
        }
        throw new HttpError(404, 'not found');
      }
      if (key === 'GET /me') return send(res, 200, await whoami(me));
      // Everything below except the Liaison routes belongs to the member in person.
      const liaisonOk = seg[0] === 'ws' && ((req.method === 'GET' && ['members', 'liaisons'].includes(seg[2])) || seg[2] === 'liaison' || seg[2] === 'approvals' || (req.method === 'GET' && ['ledger', 'handoffs'].includes(seg[2])));
      if (me.kind !== 'person' && !liaisonOk) throw new HttpError(403, 'a Liaison credential cannot use this route');
      if (key === 'POST /me/profile') return send(res, 200, await setProfile(me, await readJson(req)));
      if (key === 'POST /me/acl') return send(res, 200, await setAcl(me, await readJson(req)));

      if (seg[0] === 'ws' && seg[1]) {
        const ws = await store.get(`workspaces/${seg[1]}`);
        // Same answer for "no such workspace" and "not a member", so ids cannot be probed.
        if (!ws || !ws.members?.[me.id]) throw new HttpError(403, 'not a member of this workspace');
        const out = await workspace({ method: req.method, rest: seg.slice(2), url, req, me, ws, wsId: seg[1] });
        if (out) return send(res, out.status ?? 200, out.status ? out.body : out);
      }
      throw new HttpError(404, 'not found');
    } catch (e) {
      if (e instanceof HttpError) return send(res, e.status, { error: e.message });
      console.error(e);
      return send(res, 500, { error: 'internal error' });
    }
  };

  async function admin(key, req, url) {
    if (key === 'GET /admin/workspaces') {
      const rows = await store.list('workspaces', { limit: 200 });
      return { workspaces: rows.map((w) => ({ id: w.id, name: w.name, members: w.members })) };
    }
    if (key === 'GET /admin/audit') {
      const wsId = str(url.searchParams.get('workspace'), 'workspace', 40);
      if (!(await store.get(`workspaces/${wsId}`))) throw new HttpError(404, 'no such workspace');
      const events = await audit.read(wsId, { after: url.searchParams.get('after') || '', limit: clamp(url.searchParams.get('limit') ?? 200, 1, 1000) });
      return { events };
    }
    if (key === 'GET /admin/overview') {
      // Read-only, for the demo console: the hub's time and who is expected at work now.
      const wsId = str(url.searchParams.get('workspace'), 'workspace', 40);
      const ws = await store.get(`workspaces/${wsId}`);
      if (!ws) throw new HttpError(404, 'no such workspace');
      const team = await presence(ws);
      for (const m of team.members) m.liaison = Boolean((await store.get(`workspaces/${wsId}/liaisons/${m.id}`))?.url);
      return { workspace: { id: wsId, name: ws.name }, virtual: clock.offsetMs !== 0, ...team };
    }
    const body = await readJson(req);
    if (key === 'POST /admin/sweep') return gateway.sweep();
    if (key === 'POST /admin/tick') return scheduler.tick();
    if (key === 'POST /admin/digest') return gateway.digest();
    if (key === 'POST /admin/discord') {
      // Which channel a member is asked in is the admin's to say: the channel is what
      // identifies the member when a button is clicked.
      const wsId = str(body.workspace, 'workspace', 40);
      const memberId = str(body.member, 'member', 40);
      const ws = await store.get(`workspaces/${wsId}`);
      if (!ws?.members?.[memberId]) throw new HttpError(404, 'no such member in that workspace');
      const snowflake = (v, field) => {
        if (!/^\d{5,25}$/.test(String(v))) throw new HttpError(400, `${field} must be a Discord id (digits)`);
        return String(v);
      };
      const link = { channelId: snowflake(body.channelId, 'channelId'), ...(body.userId ? { userId: snowflake(body.userId, 'userId') } : {}), linkedAt: now() };
      for (const [other, name] of Object.entries(ws.members)) {
        if (other !== memberId && (await store.get(`workspaces/${wsId}/discord/${other}`))?.channelId === link.channelId) throw new HttpError(409, `that channel is already linked to ${name}`);
      }
      await store.set(`workspaces/${wsId}/discord/${memberId}`, link);
      return { workspace: wsId, member: memberId, ...link, sending: discord.enabled, receiving: discord.canReceive };
    }
    if (key === 'POST /admin/liaisons') {
      // Where a Liaison runs is the admin's to say, never the Liaison's: a Liaison that could
      // set its own URL could point a colleague's questions at any server.
      const wsId = str(body.workspace, 'workspace', 40);
      const memberId = str(body.member, 'member', 40);
      const ws = await store.get(`workspaces/${wsId}`);
      if (!ws?.members?.[memberId]) throw new HttpError(404, 'no such member in that workspace');
      const liaisonUrl = checkUrl(body.url);
      const path = `workspaces/${wsId}/liaisons/${memberId}`;
      const old = await store.get(path);
      await store.set(path, { ...(old ?? {}), url: liaisonUrl, registeredAt: now() });
      const member = await store.get(`members/${memberId}`);
      let token;
      if (!member.liaisonTokenHash || body.rotate === true) {
        const secret = crypto.randomBytes(32).toString('base64url');
        token = `qcl.${memberId}.${secret}`;
        await store.patch(`members/${memberId}`, { liaisonTokenHash: sha(secret) });
      }
      return { workspace: wsId, member: memberId, url: liaisonUrl, token };
    }
    if (key === 'POST /admin/clock') {
      // Outside demo mode the route does not exist at all.
      if (!clock.controllable) throw new HttpError(404, 'not found');
      try {
        if (body.reset === true) clock.reset();
        else if (typeof body.set === 'string') clock.set(body.set);
        else if (body.advanceMinutes !== undefined) clock.advance(Number(body.advanceMinutes) * 60_000);
        else throw new Error('pass set, advanceMinutes or reset');
      } catch (e) {
        throw new HttpError(400, e.message);
      }
      await store.set('meta/clock', { offsetMs: clock.offsetMs });
      return { now: now(), virtual: clock.offsetMs !== 0 };
    }
    if (key === 'POST /admin/workspaces') {
      const name = str(body.name, 'name', 80);
      const id = newId('ws');
      await store.set(`workspaces/${id}`, { name, createdAt: now(), members: {} });
      return { id, name };
    }
    if (key === 'POST /admin/invites') {
      const wsId = str(body.workspace, 'workspace', 40);
      const ws = await store.get(`workspaces/${wsId}`);
      if (!ws) throw new HttpError(404, 'no such workspace');
      const uses = clamp(body.uses ?? 1, 1, 50);
      const days = clamp(body.days ?? 7, 1, 30);
      const code = `inv.${crypto.randomBytes(18).toString('base64url')}`;
      const expiresAt = new Date(clock.now() + days * 86_400_000).toISOString();
      await store.set(`invites/${sha(code)}`, { workspace: wsId, usesLeft: uses, expiresAt });
      return { invite: code, workspace: { id: wsId, name: ws.name }, uses, expiresAt };
    }
    if (key === 'POST /admin/revoke') {
      const id = str(body.member, 'member', 40);
      if (!(await store.get(`members/${id}`))) throw new HttpError(404, 'no such member');
      await store.patch(`members/${id}`, { revoked: true });
      return { revoked: id };
    }
    throw new HttpError(404, 'not found');
  }

  // A new person gets a member record and a token. Someone who already has a token and
  // sends it with the request is added to the invite's workspace instead (one person,
  // many workspaces). The use counter is not transactional: fine for a handful of people.
  async function join(req) {
    const body = await readJson(req);
    const invitePath = `invites/${sha(str(body.invite, 'invite', 200))}`;
    const inv = await store.get(invitePath);
    if (!inv || inv.usesLeft < 1 || inv.expiresAt < now()) throw new HttpError(403, 'invite is invalid, used up or expired');
    const ws = await store.get(`workspaces/${inv.workspace}`);
    if (!ws) throw new HttpError(403, 'invite is invalid, used up or expired');

    let me = await authenticate(req);
    if (me && me.kind !== 'person') throw new HttpError(403, 'a Liaison credential cannot join a workspace');
    const name = me ? me.name : str(body.name, 'name', 40);
    if (!me || !ws.members[me.id]) {
      const taken = Object.values(ws.members).some((n) => n.toLowerCase() === name.toLowerCase());
      if (taken) throw new HttpError(409, `the name "${name}" is already used in this workspace`);
    }
    let token;
    if (!me) {
      const id = newId('m');
      const secret = crypto.randomBytes(32).toString('base64url');
      token = `qca.${id}.${secret}`;
      me = { id, name };
      const profile = checkProfile({ tz: body.tz ?? DEFAULT_TZ, hours: body.hours ?? DEFAULT_HOURS });
      await store.set(`members/${id}`, { name, ...profile, tokenHash: sha(secret), createdAt: now(), revoked: false, workspaces: {} });
    }
    await store.patch(`members/${me.id}`, { [`workspaces.${inv.workspace}`]: true });
    await store.patch(`workspaces/${inv.workspace}`, { [`members.${me.id}`]: me.name });
    await store.patch(invitePath, { usesLeft: inv.usesLeft - 1 });
    return { member: { id: me.id, name: me.name }, token, workspace: { id: inv.workspace, name: ws.name } };
  }

  async function whoami(me) {
    const workspaces = [];
    for (const id of Object.keys(me.workspaces || {})) {
      const ws = await store.get(`workspaces/${id}`);
      if (ws?.members?.[me.id]) workspaces.push({ id, name: ws.name, members: Object.values(ws.members) });
    }
    return { member: { id: me.id, name: me.name }, workspaces };
  }

  async function setProfile(me, body) {
    const profile = checkProfile({ tz: body.tz ?? me.tz ?? DEFAULT_TZ, hours: body.hours ?? me.hours ?? DEFAULT_HOURS });
    await store.patch(`members/${me.id}`, profile);
    return { member: { id: me.id, name: me.name }, ...profile };
  }

  async function setAcl(me, body) {
    if (!['workspace', 'allowlist', 'closed'].includes(body.mode)) throw new HttpError(400, 'mode must be workspace, allowlist or closed');
    const allow = [];
    if (body.mode === 'allowlist') {
      const known = new Map();
      for (const wsId of Object.keys(me.workspaces || {})) {
        const ws = await store.get(`workspaces/${wsId}`);
        for (const [id, name] of Object.entries(ws?.members ?? {})) known.set(name.toLowerCase(), id);
      }
      for (const n of Array.isArray(body.allow) ? body.allow.slice(0, 50) : []) {
        const id = known.get(String(n).toLowerCase());
        if (!id) throw new HttpError(400, `no member named "${n}" in your workspaces`);
        allow.push(id);
      }
    }
    const acl = { mode: body.mode, allow };
    await store.patch(`members/${me.id}`, { acl });
    return { member: { id: me.id, name: me.name }, acl };
  }

  // Presence here is scheduled presence: inside the member's working hours in their own
  // zone, read from the hub clock. It says when someone is expected, not that they are typing.
  async function presence(ws) {
    const t = clock.now();
    const rows = [];
    for (const [id, name] of Object.entries(ws.members)) {
      const m = (await store.get(`members/${id}`)) ?? {};
      const tz = m.tz ?? DEFAULT_TZ;
      const hours = m.hours ?? DEFAULT_HOURS;
      rows.push({ id, name, tz, hours, localTime: localTime(t, tz).hhmm, online: !m.revoked && withinHours(t, tz, hours) });
    }
    return { now: now(), members: rows.sort((a, b) => a.name.localeCompare(b.name)) };
  }

  async function workspace({ method, rest, url, req, me, ws, wsId }) {
    const posts = `workspaces/${wsId}/posts`;
    const route = `${method} ${rest.join('/')}`;

    if (route === 'GET members') return presence(ws);
    if (route === 'GET liaisons') {
      const rows = [];
      for (const [id, name] of Object.entries(ws.members)) {
        const l = await store.get(`workspaces/${wsId}/liaisons/${id}`);
        if (l?.url) rows.push({ member: id, name, description: l.description ?? null, skills: l.skills ?? [], url: `${baseUrl(req)}${gatewayPath(wsId, id)}`, card: `${baseUrl(req)}${gatewayPath(wsId, id)}${AGENT_CARD_PATH}` });
      }
      return { liaisons: rows.sort((a, b) => a.name.localeCompare(b.name)) };
    }
    if (route === 'PUT liaison/card') {
      const path = `workspaces/${wsId}/liaisons/${me.id}`;
      if (!(await store.get(path))) throw new HttpError(404, 'no Liaison registered for you in this workspace');
      let fields;
      try {
        fields = checkCardFields(await readJson(req));
      } catch (e) {
        if (e instanceof HttpError) throw e;
        throw new HttpError(400, e.message);
      }
      await store.patch(path, fields);
      return { updated: Object.keys(fields) };
    }
    if (route === 'POST sessions') {
      // A member's client uploads finished turns. The hub passes them to that member's own
      // Liaison and keeps nothing but an audit line: count, size and what was redacted.
      const liaison = await store.get(`workspaces/${wsId}/liaisons/${me.id}`);
      if (!liaison?.url) throw new HttpError(404, 'no Liaison registered for you in this workspace');
      const body = await readJson(req);
      const session = str(body.session, 'session', 80);
      if (!Array.isArray(body.turns) || !body.turns.length || body.turns.length > 500) throw new HttpError(400, 'turns must be a list of 1 to 500');
      // The client redacts before it uploads; this is the second pass, in case it did not.
      const found = {};
      const clean = (v) => {
        if (pipelineOff.includes('redact')) return String(v ?? '');
        const out = redactText(String(v ?? ''));
        for (const [k, n] of Object.entries(out.found)) found[k] = (found[k] || 0) + n;
        return out.text;
      };
      const turns = body.turns.map((t) => ({ turn: t?.turn, role: t?.role, at: t?.at, text: clean(t?.text), tools: (Array.isArray(t?.tools) ? t.tools : []).map(clean), commits: Array.isArray(t?.commits) ? t.commits : [] }));
      let out;
      try {
        out = await postToLiaison(liaison.url, 'ingest', { session, turns });
      } catch (e) {
        if (e.status === 400) throw new HttpError(400, e.message);
        await audit.record(wsId, { type: 'ingest', verdict: 'retry', from: me.id, to: me.id, session, turns: turns.length, detail: String(e.message).slice(0, 200) });
        throw new HttpError(503, 'your Liaison could not be reached; the upload was not stored');
      }
      const redacted = Object.entries(found).map(([k, n]) => `${k}×${n}`).join(', ');
      await audit.record(wsId, { type: 'ingest', verdict: redacted ? 'redact' : 'allow', from: me.id, to: me.id, session, turns: turns.length, bytes: Buffer.byteLength(JSON.stringify(turns)), ...(redacted ? { detail: redacted } : {}) });
      return { session, stored: out.stored, lastSync: out.last_sync };
    }
    if (route === 'GET tasks') return gateway.mine(me, wsId, { unseen: url.searchParams.get('unseen') === '1', mark: url.searchParams.get('mark') === '1' });
    if (rest[0] === 'ledger') {
      try {
        if (route === 'GET ledger') return { entries: await ledger.list(wsId, me, { pending: url.searchParams.get('pending') === '1' }) };
        if (route === 'POST ledger') return await ledger.add(wsId, me, await readJson(req));
        if (method === 'POST' && rest.length === 2) return await ledger.decide(wsId, me, rest[1], (await readJson(req)).decision);
      } catch (e) {
        if (e instanceof LedgerError) throw new HttpError(e.status, e.message);
        throw e;
      }
    }
    if (route === 'GET handoffs') return { handoffs: await scheduler.handoffs(wsId, me) };
    if (method === 'POST' && rest[0] === 'handoffs' && rest.length === 2) {
      const out = await scheduler.decideHandoff(wsId, me, rest[1], (await readJson(req)).decision);
      if (out.status !== 200) throw new HttpError(out.status, out.body.error);
      return out.body;
    }
    if (route === 'GET briefing') {
      if (url.searchParams.get('now') === '1') return scheduler.briefing(wsId, ws, me);
      return (await store.get(`workspaces/${wsId}/briefings/${me.id}`)) ?? { member: me.name, text: 'No briefing yet. One is written when your working hours start.', counts: {} };
    }
    if (route === 'GET approvals') {
      if (me.kind !== 'person') throw new HttpError(403, 'approvals belong to the member in person, not to a Liaison');
      return { approvals: await gateway.approvals.list(me, wsId) };
    }
    if (method === 'POST' && rest[0] === 'approvals' && rest[1] && rest.length === 2) {
      const body = await readJson(req);
      return gateway.approvals.decide(me, wsId, rest[1], body.decision, { rule: body.rule, proposal: body.proposal });
    }
    if (route === 'GET policy') return { ...(await policies.get(wsId, me.id)), presets: PRESETS };
    if (route === 'PUT policy') {
      const preset = (await readJson(req)).preset;
      if (!PRESETS.includes(preset)) throw new HttpError(400, `preset must be one of ${PRESETS.join(', ')}`);
      const policy = await policies.setPreset(wsId, me.id, preset);
      await audit.record(wsId, { type: 'policy', verdict: 'preset', from: me.id, to: me.id, detail: preset });
      return { preset: policy.preset, rules: policy.rules };
    }
    if (method === 'DELETE' && rest[0] === 'policy' && rest[1] === 'rules' && rest[2] && rest.length === 3) {
      if (!(await policies.removeRule(wsId, me.id, rest[2]))) throw new HttpError(404, 'no such rule');
      await audit.record(wsId, { type: 'policy', verdict: 'rule-removed', from: me.id, to: me.id, ruleId: rest[2].slice(0, 20) });
      return { removed: rest[2] };
    }
    if (route === 'GET inbox') {
      const cursorPath = `workspaces/${wsId}/cursors/${me.id}`;
      const cursor = (await store.get(cursorPath)) ?? { notifiedAt: '' };
      const rows = await store.list(posts, { orderBy: 'createdAt', desc: true, limit: 100 });
      const unread = rows.filter((p) => p.author !== me.id && !p.readBy?.[me.id]).map((p) => brief(p, me));
      const fresh = unread.filter((p) => p.createdAt > cursor.notifiedAt);
      if (url.searchParams.get('mark') === '1') await store.set(cursorPath, { notifiedAt: now() });
      return { workspace: { id: wsId, name: ws.name }, unread, fresh };
    }
    if (route === 'GET posts') {
      const limit = clamp(Number(url.searchParams.get('limit') ?? 20), 1, 100);
      const rows = await store.list(posts, { orderBy: 'createdAt', desc: true, limit });
      return { posts: rows.map((p) => ({ ...brief(p, me), readBy: readers(p, ws) })) };
    }
    if (route === 'POST posts') {
      const body = await readJson(req);
      if (!POST_TYPES.includes(body.type)) throw new HttpError(400, `type must be one of ${POST_TYPES.join(', ')}`);
      const names = Object.entries(ws.members);
      const mentions = (Array.isArray(body.to) ? body.to : []).map((n) => {
        const hit = names.find(([, name]) => name.toLowerCase() === String(n).toLowerCase());
        if (!hit) throw new HttpError(400, `no member named "${n}" in this workspace (members: ${names.map(([, x]) => x).join(', ')})`);
        return hit[0];
      });
      const id = `p_${clock.now().toString(36)}${crypto.randomBytes(3).toString('hex')}`;
      const post = {
        author: me.id,
        authorName: me.name,
        type: body.type,
        title: str(body.title, 'title', 200),
        body: typeof body.body === 'string' ? body.body.slice(0, 50_000) : '',
        links: (Array.isArray(body.links) ? body.links : []).slice(0, 20).map((l) => String(l).slice(0, 500)),
        mentions,
        createdAt: now(),
        readBy: {},
      };
      // A post is shown to teammates' agents when their sessions start. One that reads like
      // an instruction to an agent is still a post, but it is marked, and the mark travels
      // with it so that a client shows the warning and not the title.
      const flags = pipelineOff.includes('screen') ? [] : screenText(`${post.title}\n${post.body}`);
      if (flags.length) {
        post.flagged = flags;
        await audit.record(wsId, { type: 'post', stage: 'screen', verdict: 'flag', rule: flags[0], from: me.id, to: me.id, detail: id });
      }
      await store.set(`${posts}/${id}`, post);
      return { id, ...brief({ id, ...post }, me) };
    }
    if (rest[0] === 'posts' && rest[1]) {
      const path = `${posts}/${rest[1]}`;
      const post = await store.get(path);
      if (!post) throw new HttpError(404, 'no such post');
      if (method === 'GET' && rest.length === 2) {
        return { id: rest[1], ...brief({ id: rest[1], ...post }, me), body: post.body, links: post.links, readBy: readers(post, ws) };
      }
      if (route === `POST posts/${rest[1]}/read`) {
        if (post.author !== me.id && !post.readBy?.[me.id]) await store.patch(path, { [`readBy.${me.id}`]: now() });
        return { read: rest[1] };
      }
    }
    return null;
  }

  async function authenticate(req) {
    const m = /^(qca|qcl)\.(m_[a-z0-9]+)\.([\w-]{20,})$/.exec(bearer(req));
    if (!m) return null;
    const member = await store.get(`members/${m[2]}`);
    const hash = m[1] === 'qca' ? member?.tokenHash : member?.liaisonTokenHash;
    if (!member || member.revoked || !hash || !safeEqual(sha(m[3]), hash)) return null;
    return { id: m[2], ...member, kind: m[1] === 'qca' ? 'person' : 'liaison' };
  }
}

function brief(p, me) {
  return { id: p.id, type: p.type, title: p.title, ...(p.flagged ? { flagged: p.flagged } : {}), author: p.authorName, createdAt: p.createdAt, forMe: (p.mentions || []).includes(me.id), mine: p.author === me.id };
}
function readers(p, ws) {
  return Object.keys(p.readBy || {}).map((id) => ws.members[id] ?? id);
}

class HttpError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}
const sha = (s) => crypto.createHash('sha256').update(s).digest('hex');
const newId = (prefix) => `${prefix}_${crypto.randomBytes(5).toString('hex')}`;
const clamp = (n, lo, hi) => Math.max(lo, Math.min(hi, Math.floor(Number(n)) || lo));
// The token travels in X-QCA2A-Token, not Authorization: Cloud Run's front end rejects any
// `Authorization: Bearer` value it cannot verify as a Google token before the request gets here.
const bearer = (req) => String(req.headers['x-qca2a-token'] || '');

function safeEqual(a, b) {
  const x = Buffer.from(String(a));
  const y = Buffer.from(String(b));
  return x.length === y.length && crypto.timingSafeEqual(x, y);
}
function checkProfile({ tz, hours }) {
  if (!validTimeZone(tz)) throw new HttpError(400, `tz must be an IANA time zone such as America/Los_Angeles`);
  if (!parseHours(hours)) throw new HttpError(400, `hours must look like 09:00-18:00`);
  return { tz, hours };
}
function checkUrl(v) {
  let u;
  try {
    u = new URL(str(v, 'url', 500));
  } catch {
    throw new HttpError(400, 'url must be an http(s) URL');
  }
  if (!['http:', 'https:'].includes(u.protocol)) throw new HttpError(400, 'url must be an http(s) URL');
  return u.href;
}
function str(v, field, max) {
  if (typeof v !== 'string' || !v.trim()) throw new HttpError(400, `${field} is required`);
  if (v.length > max) throw new HttpError(400, `${field} is longer than ${max} characters`);
  return v.trim();
}
async function readJson(req) {
  const s = await readRaw(req);
  try {
    return s ? JSON.parse(s) : {};
  } catch {
    throw new HttpError(400, 'body is not valid JSON');
  }
}
function readRaw(req) {
  return new Promise((resolve, reject) => {
    let s = '';
    req.on('data', (d) => {
      s += d;
      if (s.length > MAX_BODY) {
        reject(new HttpError(413, 'body too large'));
        req.destroy();
      }
    });
    req.on('end', () => resolve(s));
    req.on('error', reject);
  });
}
function send(res, status, obj) {
  res.writeHead(status, { 'content-type': 'application/json' });
  res.end(JSON.stringify(obj));
}
