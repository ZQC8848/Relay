// Stage 2, who may ask whom. The target must have a Liaison registered, and the target's
// own setting decides who may reach it: everyone in the workspace (default), a named list,
// or nobody. A member may always ask their own Liaison.
export const name = 'acl';

export async function run(ctx) {
  if (!ctx.liaison?.url) return { verdict: 'deny', rule: 'no-liaison', reason: `${ctx.target.name} has no Liaison registered` };
  if (ctx.target.id === ctx.me.id) return { verdict: 'allow' };
  const acl = ctx.target.acl ?? { mode: 'workspace' };
  if (acl.mode === 'closed') return { verdict: 'deny', rule: 'target-closed', reason: `${ctx.target.name} is not accepting questions` };
  if (acl.mode === 'allowlist' && !(acl.allow || []).includes(ctx.me.id)) return { verdict: 'deny', rule: 'not-on-allowlist', reason: `${ctx.target.name} has not allowed questions from you` };
  return { verdict: 'allow' };
}
