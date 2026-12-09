// The audit log: one append-only stream of structured events per workspace. Every policy
// verdict and every task transition goes through here, to the store (for the demo console
// and the evaluation harness) and to stdout as one JSON line (for Cloud Logging).
//
// Events never carry message content, only sizes and a SHA-256, so the log can be read
// more widely than the tasks themselves.
import crypto from 'node:crypto';

export function createAudit(store, clock, { log = (line) => console.log(line) } = {}) {
  let counter = 0;
  return {
    async record(wsId, event) {
      // Sortable: time, then a per-process counter, then noise against two instances colliding.
      const seq = `${clock.now().toString(36).padStart(9, '0')}${(counter++ % 1_679_616).toString(36).padStart(4, '0')}${crypto.randomBytes(2).toString('hex')}`;
      const row = { seq, at: clock.iso(), ...event };
      await store.set(`workspaces/${wsId}/audit/a_${seq}`, row);
      log(JSON.stringify({ severity: event.verdict === 'deny' ? 'WARNING' : 'INFO', relay: 'audit', workspace: wsId, ...row }));
      return row;
    },
    // Events after `after` (a seq), oldest first.
    async read(wsId, { after = '', limit = 200 } = {}) {
      const rows = await store.list(`workspaces/${wsId}/audit`, { orderBy: 'seq', limit: 1000 });
      return rows.filter((r) => r.seq > after).slice(0, limit).map(({ id, ...r }) => r);
    },
  };
}

export const sha256 = (s) => crypto.createHash('sha256').update(s).digest('hex');
