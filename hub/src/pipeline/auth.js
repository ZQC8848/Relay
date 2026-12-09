// Stage 1, identity binding. The caller was authenticated by its token before the pipeline
// ran; this stage makes that identity the only one the message can carry. Anything the
// caller wrote under `metadata.relay` (a sender, a hop count, a grant) is discarded, because
// those fields are the hub's to set. Cannot be switched off.
export const name = 'auth';
export const mandatory = true;

export async function run(ctx) {
  const claimed = ctx.message.metadata?.relay;
  if (ctx.message.metadata) delete ctx.message.metadata.relay;
  ctx.from = { id: ctx.me.id, name: ctx.me.name, kind: ctx.me.kind };
  if (claimed !== undefined) return { verdict: 'flag', rule: 'stripped-relay-metadata', detail: `caller supplied relay fields: ${Object.keys(claimed).join(', ').slice(0, 120)}` };
  return { verdict: 'allow' };
}
