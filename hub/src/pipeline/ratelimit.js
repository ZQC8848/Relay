// Stage 4, rate limit per ordered pair of members, on the hub clock. Fixed windows: the
// counter resets when a window ends. Not transactional, which is fine at team size.
export const name = 'ratelimit';

export const DEFAULTS = { max: 20, windowMinutes: 10 };

export async function run(ctx) {
  const { max, windowMinutes } = { ...DEFAULTS, ...ctx.config.rateLimit };
  const path = `workspaces/${ctx.wsId}/ratelimits/${ctx.me.id}__${ctx.target.id}`;
  const now = ctx.clock.now();
  const windowMs = windowMinutes * 60_000;
  const row = (await ctx.store.get(path)) ?? { windowStart: 0, count: 0 };
  const fresh = now - row.windowStart >= windowMs || now < row.windowStart;
  const count = fresh ? 1 : row.count + 1;
  if (count > max) return { verdict: 'deny', rule: 'pair-rate-limit', reason: `more than ${max} requests to ${ctx.target.name} in ${windowMinutes} minutes` };
  await ctx.store.set(path, { windowStart: fresh ? now : row.windowStart, count });
  return { verdict: 'allow' };
}
