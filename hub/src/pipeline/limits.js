// Stage 3, size, depth and length limits.
//
// Hops stop agents from asking each other in a loop. The count is derived by the hub, not
// claimed by the caller: a person starts at 0; a Liaison starts one above the deepest task
// it is serving at that moment (a task addressed to its owner and still working).
export const name = 'limits';

export const DEFAULTS = { maxHops: 3, maxMessageBytes: 16 * 1024, maxTurns: 8 };

export async function run(ctx) {
  const limits = { ...DEFAULTS, ...ctx.config.limits };
  if (ctx.text === null) return { verdict: 'deny', rule: 'unsupported-part', reason: 'only text parts are relayed' };
  const bytes = Buffer.byteLength(ctx.text);
  if (bytes === 0) return { verdict: 'deny', rule: 'empty-message', reason: 'the message has no text' };
  if (bytes > limits.maxMessageBytes) return { verdict: 'deny', rule: 'message-too-large', reason: `message is ${bytes} bytes, limit ${limits.maxMessageBytes}` };

  if (ctx.task) {
    if (ctx.task.turns >= limits.maxTurns) return { verdict: 'deny', rule: 'too-many-turns', reason: `task already has ${ctx.task.turns} turns, limit ${limits.maxTurns}` };
    ctx.hops = ctx.task.hops;
    return { verdict: 'allow' };
  }
  ctx.hops = 0;
  if (ctx.me.kind === 'liaison') {
    const serving = (await ctx.tasks.recent(ctx.wsId)).filter((t) => t.to === ctx.me.id && t.state === 'TASK_STATE_WORKING');
    ctx.hops = 1 + Math.max(0, ...serving.map((t) => t.hops));
  }
  if (ctx.hops > limits.maxHops) return { verdict: 'deny', rule: 'hop-limit', reason: `this request would be hop ${ctx.hops}, limit ${limits.maxHops}` };
  return { verdict: 'allow' };
}
