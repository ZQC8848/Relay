// The team's decision ledger: who decided what, when, on what evidence, and what it replaced.
// It is the one thing the hub keeps that the whole workspace reads, so nothing gets into it
// on a Liaison's say-so.
//
//   proposed   a Liaison found a decision in its owner's sessions. Only the owner sees it.
//   approved   the owner said yes in person (or wrote the entry themself). Everyone sees it.
//   rejected   the owner said no. Kept, so the same turn is not proposed again.
//
// A proposal's id is derived from the member, session and turn, so proposing the same
// decision twice changes nothing. Every text passes the screening and redaction rules on
// the way in: an entry is read by every Liaison in the workspace.
//
// Stored at workspaces/<ws>/ledger/<id>.
import crypto from 'node:crypto';
import { redactText } from './pipeline/redact.js';
import { screenText } from './pipeline/screen.js';

const clip = (v, n) => String(v ?? '').replace(/\s+/g, ' ').trim().slice(0, n);
const sha7 = (v) => (/^[0-9a-f]{7,40}$/i.test(String(v ?? '')) ? String(v).slice(0, 12).toLowerCase() : null);

export class LedgerError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

export function createLedger(store, clock, audit) {
  const coll = (wsId) => `workspaces/${wsId}/ledger`;
  const all = (wsId) => store.list(coll(wsId), { orderBy: 'decidedAt', desc: true, limit: 500 });

  // Text that reads like an instruction never becomes an entry; secrets are cut out of the rest.
  function clean(text, limit) {
    const t = clip(text, limit);
    if (!t) return null;
    const hits = screenText(t);
    return hits.length ? { hits } : { text: redactText(t).text };
  }

  const shown = (e) => ({ id: e.id, member: e.memberName, memberId: e.member, text: e.text, ...(e.why ? { why: e.why } : {}), decidedAt: e.decidedAt, state: e.state,
    ...(e.source ? { source: e.source } : {}), ...(e.commit ? { commit: e.commit } : {}), ...(e.supersedes ? { supersedes: e.supersedes } : {}),
    ...(e.supersededBy ? { supersededBy: e.supersededBy } : {}), proposedBy: e.proposedBy, ...(e.approvedAt ? { approvedAt: e.approvedAt } : {}) });

  return {
    // From a member's Liaison, by way of the hub's own handoff job. Returns how many are new.
    async propose(wsId, member, items) {
      const out = { proposed: 0, known: 0, dropped: 0 };
      for (const item of (Array.isArray(items) ? items : []).slice(0, 20)) {
        const session = clip(item?.session, 80);
        const text = clean(item?.text, 400);
        if (!text || !session || !Number.isInteger(item?.turn)) {
          out.dropped++;
          continue;
        }
        if (text.hits) {
          out.dropped++;
          await audit.record(wsId, { type: 'ledger', stage: 'screen', verdict: 'deny', rule: text.hits[0], from: member.id, to: member.id });
          continue;
        }
        const id = `d_${crypto.createHash('sha256').update(`${member.id}|${session}|${item.turn}`).digest('hex').slice(0, 12)}`;
        if (await store.get(`${coll(wsId)}/${id}`)) {
          out.known++;
          continue;
        }
        const decidedAt = Number.isNaN(Date.parse(item.at)) ? clock.iso() : new Date(item.at).toISOString();
        await store.set(`${coll(wsId)}/${id}`, { member: member.id, memberName: member.name, text: text.text, decidedAt, state: 'proposed', proposedBy: 'liaison', proposedAt: clock.iso(),
          source: { session, turn: item.turn }, ...(sha7(item.commit) ? { commit: sha7(item.commit) } : {}) });
        await audit.record(wsId, { type: 'ledger', verdict: 'proposed', entry: id, from: member.id, to: member.id });
        out.proposed++;
      }
      return out;
    },

    // The owner writing an entry themself: no second step, they are the approval.
    async add(wsId, me, body) {
      if (me.kind !== 'person') throw new LedgerError(403, 'only a member in person writes to the ledger');
      const text = clean(body?.text, 400);
      if (!text) throw new LedgerError(400, 'text is required');
      if (text.hits) throw new LedgerError(400, `the text reads like an instruction to an agent (${text.hits[0]}); say what was decided`);
      const why = body?.why ? clean(body.why, 400) : null;
      if (why?.hits) throw new LedgerError(400, `the reason reads like an instruction to an agent (${why.hits[0]})`);
      let old = null;
      if (body?.supersedes) {
        old = await store.get(`${coll(wsId)}/${clip(body.supersedes, 40)}`);
        if (!old || old.state !== 'approved') throw new LedgerError(404, 'no approved entry with that id to supersede');
      }
      const id = `d_${crypto.randomBytes(6).toString('hex')}`;
      const entry = { member: me.id, memberName: me.name, text: text.text, ...(why ? { why: why.text } : {}), decidedAt: clock.iso(), state: 'approved', proposedBy: 'owner', proposedAt: clock.iso(), approvedAt: clock.iso(),
        ...(sha7(body?.commit) ? { commit: sha7(body.commit) } : {}), ...(old ? { supersedes: clip(body.supersedes, 40) } : {}) };
      await store.set(`${coll(wsId)}/${id}`, entry);
      // The older entry stays, marked. A ledger that forgets what was overturned cannot say what changed.
      if (old) await store.patch(`${coll(wsId)}/${clip(body.supersedes, 40)}`, { supersededBy: id });
      await audit.record(wsId, { type: 'ledger', verdict: 'approved', entry: id, from: me.id, to: me.id, decidedBy: me.id, ...(old ? { detail: `supersedes ${clip(body.supersedes, 40)}` } : {}) });
      return shown({ id, ...entry });
    },

    // Approve or reject a proposal. Only its owner, only in person.
    async decide(wsId, me, id, decision) {
      if (me.kind !== 'person') throw new LedgerError(403, 'a ledger entry is approved by the member in person, not by a Liaison');
      if (!['approve', 'reject'].includes(decision)) throw new LedgerError(400, 'decision must be approve or reject');
      const entry = await store.get(`${coll(wsId)}/${id}`);
      if (!entry || entry.member !== me.id) throw new LedgerError(404, 'no such proposal of yours');
      if (entry.state !== 'proposed') throw new LedgerError(409, `already ${entry.state}`);
      const patch = decision === 'approve' ? { state: 'approved', approvedAt: clock.iso() } : { state: 'rejected', rejectedAt: clock.iso() };
      await store.patch(`${coll(wsId)}/${id}`, patch);
      await audit.record(wsId, { type: 'ledger', verdict: patch.state, entry: id, from: me.id, to: me.id, decidedBy: me.id, ...(me.via ? { via: me.via } : {}) });
      return shown({ id, ...entry, ...patch });
    },

    // Approved entries for anyone in the workspace; a member in person also sees their own proposals.
    async list(wsId, me, { pending = false } = {}) {
      const rows = await all(wsId);
      if (pending) return me.kind === 'person' ? rows.filter((e) => e.state === 'proposed' && e.member === me.id).map(shown) : [];
      return rows.filter((e) => e.state === 'approved').map(shown);
    },
  };
}
