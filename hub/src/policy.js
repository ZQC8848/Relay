// Each member's disclosure policy, per workspace: a preset, plus the standing rules that
// member has made ("always allow this scope for this asker").
//
// The hub stores the policy and hands it to the member's Liaison with every question; the
// Liaison classifies the question and applies it (liaison/relay_liaison/policy.py). Only the
// member in person can change what is stored here. A Liaison cannot, and neither can a model.
//
// Stored at workspaces/<ws>/policies/<member>.
import crypto from 'node:crypto';

export const PRESETS = ['open', 'default', 'strict'];
export const SCOPES = ['status', 'decisions', 'code-rationale', 'raw-sessions', 'unknown', 'secrets'];
// No rule and no approval opens this scope.
export const NEVER = 'secrets';

export function createPolicies(store, clock) {
  const path = (wsId, memberId) => `workspaces/${wsId}/policies/${memberId}`;
  const read = async (wsId, memberId) => ({ preset: 'default', rules: [], ...((await store.get(path(wsId, memberId))) ?? {}) });
  return {
    get: read,
    async setPreset(wsId, memberId, preset) {
      if (!PRESETS.includes(preset)) throw new Error(`preset must be one of ${PRESETS.join(', ')}`);
      const policy = await read(wsId, memberId);
      await store.set(path(wsId, memberId), { ...policy, preset, updatedAt: clock.iso() });
      return { ...policy, preset };
    },
    // Returns the rule, new or already there.
    async addRule(wsId, memberId, { scope, asker, askerName, fromTask }) {
      if (!SCOPES.includes(scope) || scope === NEVER) throw new Error(`no rule can allow the ${scope} scope`);
      const policy = await read(wsId, memberId);
      const same = policy.rules.find((r) => r.scope === scope && r.asker === asker);
      if (same) return same;
      const rule = { id: `r_${crypto.randomBytes(4).toString('hex')}`, scope, asker, askerName, createdAt: clock.iso(), ...(fromTask ? { fromTask } : {}) };
      await store.set(path(wsId, memberId), { ...policy, rules: [...policy.rules, rule], updatedAt: clock.iso() });
      return rule;
    },
    async removeRule(wsId, memberId, ruleId) {
      const policy = await read(wsId, memberId);
      const rules = policy.rules.filter((r) => r.id !== ruleId);
      if (rules.length === policy.rules.length) return false;
      await store.set(path(wsId, memberId), { ...policy, rules, updatedAt: clock.iso() });
      return true;
    },
    // What the owner's Liaison is told when `asker` asks.
    async forAsker(wsId, ownerId, askerId) {
      const policy = await read(wsId, ownerId);
      return { preset: policy.preset, allow: policy.rules.filter((r) => r.asker === askerId && r.scope !== NEVER).map((r) => r.scope) };
    },
  };
}
