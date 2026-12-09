// The jobs that run on the clock, per member, in that member's own time zone:
//
//   handoff    when a member's working hours end: their Liaison says what the day held
//              (decisions, open items, commits); the hub publishes it to the team, or holds
//              it for the owner when their policy is strict, and files the decisions as
//              ledger proposals for the owner to approve.
//   briefing   when a member's working hours start: what is waiting for them. Unread posts,
//              approval requests, ledger proposals, held handoffs, answers that came in.
//   sweep      once an hour: expire approvals nobody decided, retry unreachable Liaisons.
//
// Nothing here has a timer. `tick()` looks at the hub clock, works out which boundaries have
// passed since the last tick, and runs what is due; something outside calls it (Cloud
// Scheduler every few minutes, a demo after it moves the clock). So the jobs follow the
// virtual clock like everything else, and a tick that comes late still does the work once.
//
// The hub composes every text itself from structured items. No model runs here.
import { localTime, parseHours } from './clock.js';
import { redactText } from './pipeline/redact.js';
import { screenText } from './pipeline/screen.js';

const HOUR = 3_600_000;
const DEFAULT_TZ = 'UTC';
const DEFAULT_HOURS = '09:00-18:00';
const GIVE_UP_HOURS = 12; // a handoff whose Liaison stays unreachable this long is skipped

// The latest instant at or before `ms` at which the wall clock in `tz` read `minutes` past midnight.
export function lastBoundary(ms, tz, minutes) {
  const delta = (localTime(ms, tz).minutes - minutes + 1440) % 1440;
  return Math.floor(ms / 60_000) * 60_000 - delta * 60_000;
}

const line = (v, n = 300) => String(v ?? '').replace(/\s+/g, ' ').trim().slice(0, n);

export function createScheduler({ store, clock, audit, gateway, ledger, policies, postToLiaison, notify }) {
  const iso = (ms) => new Date(ms).toISOString();
  const statePath = (wsId, id) => `workspaces/${wsId}/schedule/${id}`;

  // Items from a Liaison are text written by a model over a member's sessions. Each one is
  // screened and redacted here before the hub shows it to anyone.
  function items(raw, limit) {
    const out = [];
    for (const x of (Array.isArray(raw) ? raw : []).slice(0, limit)) {
      const text = line(x?.text);
      if (!text || screenText(text).length) continue;
      out.push({ ...x, text: redactText(text).text });
    }
    return out;
  }

  function handoffText(name, h) {
    const local = (t) => t.slice(0, 16).replace('T', ' ');
    const status = (d) => (d.status === 'landed' ? `landed in ${d.commit}` : d.status === 'reversed' ? 'reversed since' : 'discussed, not in the code');
    return [
      `${name}'s day, ${local(h.since)} to ${local(h.until)} UTC. Written by ${name}'s Liaison from ${h.sessions} session(s); nobody has reviewed it.`,
      h.decisions.length ? 'Decided:' : null,
      ...h.decisions.map((d) => `- ${d.text} [${status(d)}] (${d.session}#${d.turn})`),
      h.open.length ? 'Left open:' : null,
      ...h.open.map((d) => `- ${d.text} (${d.session}#${d.turn})`),
      h.commits.length ? 'Commits:' : null,
      ...h.commits.map((c) => `- ${c.sha} ${c.subject}`),
    ].filter(Boolean).join('\n');
  }

  // One member's handoff for one window. Returns what happened; throws if the Liaison could not be reached.
  async function handoff(wsId, member, since, until) {
    const liaison = await store.get(`workspaces/${wsId}/liaisons/${member.id}`);
    if (!liaison?.url) return { member: member.name, state: 'skipped', detail: 'no Liaison' };
    const raw = await postToLiaison(liaison.url, 'handoff', { since, until });
    const h = { since, until, sessions: Number(raw.sessions) || 0, decisions: items(raw.decisions, 12), open: items(raw.open, 12),
      commits: (Array.isArray(raw.commits) ? raw.commits : []).slice(0, 20).map((c) => ({ sha: line(c?.sha, 12), subject: redactText(line(c?.subject, 200)).text })).filter((c) => /^[0-9a-f]{7,12}$/.test(c.sha) && !screenText(c.subject).length) };
    const dropped = [raw.decisions, raw.open].reduce((n, list) => n + (Array.isArray(list) ? list.filter((x) => screenText(line(x?.text)).length).length : 0), 0);
    const id = `h_${member.id}_${until.replace(/\D/g, '').slice(0, 12)}`;
    const record = { member: member.id, memberName: member.name, since, until, createdAt: clock.iso(), sessions: h.sessions, decisions: h.decisions.length, open: h.open.length, commits: h.commits.length };
    if (!h.decisions.length && !h.open.length && !h.commits.length) {
      await store.set(`workspaces/${wsId}/handoffs/${id}`, { ...record, state: 'empty' });
      await audit.record(wsId, { type: 'handoff', verdict: 'empty', from: member.id, to: member.id });
      return { member: member.name, state: 'empty', id };
    }
    const text = handoffText(member.name, h);
    // What a handoff tells the team is what the member's Liaison would tell a teammate who
    // asked, under the open and default presets. Under strict the owner is asked first.
    const preset = (await policies.get(wsId, member.id)).preset;
    const held = preset === 'strict';
    let postId = null;
    if (!held) postId = await publish(wsId, member, id, text, until);
    await store.set(`workspaces/${wsId}/handoffs/${id}`, { ...record, state: held ? 'held' : 'published', text, ...(postId ? { postId } : {}) });
    // Only decisions that stand are offered to the ledger; a reversed one is history, not a decision.
    const proposals = await ledger.propose(wsId, member, h.decisions.filter((d) => d.status !== 'reversed'));
    await audit.record(wsId, { type: 'handoff', verdict: held ? 'held' : 'published', from: member.id, to: member.id, handoff: id, detail: `${h.decisions.length} decision(s), ${h.open.length} open, ${h.commits.length} commit(s); ${proposals.proposed} ledger proposal(s)${dropped ? `; ${dropped} item(s) dropped by screening` : ''}` });
    return { member: member.name, state: held ? 'held' : 'published', id, ...(postId ? { postId } : {}), proposals: proposals.proposed };
  }

  async function publish(wsId, member, handoffId, text, until) {
    const postId = `p_${clock.now().toString(36)}${handoffId.slice(-6)}`;
    await store.set(`workspaces/${wsId}/posts/${postId}`, { author: member.id, authorName: `${member.name}'s Liaison`, byLiaison: true, type: 'handoff',
      title: `Handoff from ${member.name}, ${until.slice(0, 10)}`, body: text, links: [], mentions: [], createdAt: clock.iso(), readBy: {}, handoff: handoffId });
    return postId;
  }

  // The owner releasing or dropping a handoff that was held for them.
  async function decideHandoff(wsId, me, id, decision) {
    if (me.kind !== 'person') return { status: 403, body: { error: 'a held handoff is released by the member in person' } };
    if (!['publish', 'discard'].includes(decision)) return { status: 400, body: { error: 'decision must be publish or discard' } };
    const h = await store.get(`workspaces/${wsId}/handoffs/${id}`);
    if (!h || h.member !== me.id) return { status: 404, body: { error: 'no such handoff of yours' } };
    if (h.state !== 'held') return { status: 409, body: { error: `already ${h.state}` } };
    const postId = decision === 'publish' ? await publish(wsId, { id: me.id, name: me.name }, id, h.text, h.until) : null;
    await store.patch(`workspaces/${wsId}/handoffs/${id}`, { state: decision === 'publish' ? 'published' : 'discarded', ...(postId ? { postId } : {}) });
    await audit.record(wsId, { type: 'handoff', verdict: decision === 'publish' ? 'published' : 'discarded', from: me.id, to: me.id, handoff: id, decidedBy: me.id });
    return { status: 200, body: { id, state: decision === 'publish' ? 'published' : 'discarded', ...(postId ? { postId } : {}) } };
  }

  async function handoffs(wsId, me) {
    const rows = await store.list(`workspaces/${wsId}/handoffs`, { orderBy: 'createdAt', desc: true, limit: 50 });
    return rows.filter((h) => h.state === 'published' || (h.member === me.id && me.kind === 'person' && h.state === 'held'))
      .map((h) => ({ id: h.id, member: h.memberName, state: h.state, since: h.since, until: h.until, decisions: h.decisions, open: h.open, commits: h.commits, ...(h.postId ? { postId: h.postId } : {}), ...(h.member === me.id ? { text: h.text } : {}) }));
  }

  // What is waiting for one member, composed now. Titles and questions are other people's
  // text: each is one clipped line, and anything that reads like an instruction is left out.
  async function briefing(wsId, ws, member) {
    const me = { id: member.id, name: member.name, kind: 'person' };
    const safe = (t, n) => (screenText(String(t ?? '')).length ? '(held back by screening)' : line(t, n));
    const posts = (await store.list(`workspaces/${wsId}/posts`, { orderBy: 'createdAt', desc: true, limit: 100 })).filter((p) => p.author !== member.id && !p.readBy?.[member.id]);
    const approvals = await gateway.approvals.list(me, wsId);
    const proposals = await ledger.list(wsId, me, { pending: true });
    const held = (await handoffs(wsId, me)).filter((h) => h.state === 'held');
    const answers = (await gateway.mine(me, wsId, { unseen: true })).tasks;
    const sections = [
      [posts.length, `${posts.length} unread post(s) from the team`, posts.slice(0, 8).map((p) => `- ${p.id} [${p.type}] ${safe(p.title, 120)}, from ${line(p.authorName, 40)}`)],
      [approvals.length, `${approvals.length} request(s) waiting for your approval`, approvals.slice(0, 8).map((a) => `- ${a.taskId} ${a.from} asks: "${safe(a.question, 120)}" [${a.scope}], expires ${a.expiresAt.slice(0, 16)}Z`)],
      [proposals.length, `${proposals.length} decision(s) your Liaison proposes for the team ledger`, proposals.slice(0, 8).map((e) => `- ${e.id} ${e.text}`)],
      [held.length, `${held.length} handoff(s) held for your review`, held.map((h) => `- ${h.id} (${h.decisions} decision(s), ${h.open} open, ${h.commits} commit(s))`)],
      [answers.length, `${answers.length} answer(s) to your earlier questions`, answers.slice(0, 8).map((t) => `- ${t.taskId} from ${t.to}'s Liaison: "${line(t.question, 100)}"`)],
    ].filter(([n]) => n);
    const counts = { posts: posts.length, approvals: approvals.length, proposals: proposals.length, held: held.length, answers: answers.length };
    const text = sections.length ? [`Briefing for ${member.name}, ${ws.name}.`, ...sections.flatMap(([, head, rows]) => [`${head}:`, ...rows])].join('\n') : `Briefing for ${member.name}, ${ws.name}: nothing is waiting for you.`;
    return { member: member.name, createdAt: clock.iso(), counts, text };
  }

  async function tick() {
    const now = clock.now();
    const out = { now: iso(now), handoffs: [], briefings: [], sweep: null };
    const due = [];
    for (const ws of await store.list('workspaces', { limit: 200 })) {
      for (const [id, name] of Object.entries(ws.members ?? {})) {
        const m = (await store.get(`members/${id}`)) ?? {};
        if (m.revoked) continue;
        const tz = m.tz ?? DEFAULT_TZ;
        const hours = parseHours(m.hours ?? DEFAULT_HOURS) ?? parseHours(DEFAULT_HOURS);
        const ended = iso(lastBoundary(now, tz, hours.end));
        const started = iso(lastBoundary(now, tz, hours.start));
        const state = await store.get(statePath(ws.id, id));
        // The first time a member is seen, the boundaries already behind them are noted, not
        // acted on: turning the scheduler on must not replay yesterday.
        if (!state) {
          await store.set(statePath(ws.id, id), { handoffAt: ended, briefingAt: started });
          continue;
        }
        due.push({ ws, member: { id, name }, state, ended, started });
      }
    }
    // Handoffs first, so that a briefing made in the same tick already lists them.
    for (const d of due) {
      if (d.ended === d.state.handoffAt) continue;
      try {
        out.handoffs.push(await handoff(d.ws.id, d.member, d.state.handoffAt, d.ended));
        await store.patch(statePath(d.ws.id, d.member.id), { handoffAt: d.ended });
      } catch (e) {
        const stale = now - Date.parse(d.ended) > GIVE_UP_HOURS * HOUR;
        await audit.record(d.ws.id, { type: 'handoff', verdict: stale ? 'skipped' : 'retry', from: d.member.id, to: d.member.id, detail: String(e.message).slice(0, 200) });
        if (stale) await store.patch(statePath(d.ws.id, d.member.id), { handoffAt: d.ended });
        out.handoffs.push({ member: d.member.name, state: stale ? 'skipped' : 'retry', detail: String(e.message).slice(0, 120) });
      }
    }
    for (const d of due) {
      if (d.started === d.state.briefingAt) continue;
      const b = await briefing(d.ws.id, d.ws, d.member);
      await store.set(`workspaces/${d.ws.id}/briefings/${d.member.id}`, { ...b, for: d.started });
      await store.patch(statePath(d.ws.id, d.member.id), { briefingAt: d.started });
      // The start of the day is also when approval requests that were not urgent are pushed.
      const pushed = (await notify.briefing?.(d.ws.id, d.member.id, b.text)) ?? false;
      const digest = await gateway.digest({ to: d.member.id, wsId: d.ws.id });
      await audit.record(d.ws.id, { type: 'briefing', verdict: 'allow', from: d.member.id, to: d.member.id, detail: Object.entries(b.counts).map(([k, n]) => `${k}:${n}`).join(' ') });
      out.briefings.push({ member: d.member.name, counts: b.counts, pushed, approvalsPushed: digest.sent });
    }
    const sys = (await store.get('system/scheduler')) ?? {};
    if (!sys.sweptAt || now - Date.parse(sys.sweptAt) >= HOUR) {
      out.sweep = await gateway.sweep();
      await store.set('system/scheduler', { ...sys, sweptAt: iso(now) });
    }
    return out;
  }

  return { tick, briefing, handoffs, decideHandoff };
}

