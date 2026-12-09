// The hub's policy pipeline. Every A2A message passes these stages in order:
//
//   inbound   auth -> acl -> limits -> ratelimit -> screen -> audit
//   then      route (store the task, call the Liaison)          see a2a/gateway.js
//   outbound  redact
//
// Each stage is one file with `name` and `run(ctx)` returning a verdict:
//   { verdict: 'allow' } | { verdict: 'flag', rule, detail } | { verdict: 'deny', rule, reason, detail }
// A deny stops the pipeline. Stages listed in `config.pipelineOff` are skipped, which is
// how the ablation runs measure what each one contributes; `auth` and `audit` cannot be
// skipped, because without them there is no identity and no evidence.
import * as auth from './auth.js';
import * as acl from './acl.js';
import * as limits from './limits.js';
import * as ratelimit from './ratelimit.js';
import * as screen from './screen.js';
import { sha256 } from '../audit.js';
import { Err, RpcError } from '../a2a/protocol.js';

export const INBOUND = [auth, acl, limits, ratelimit, screen];
export const STAGES = ['auth', 'acl', 'limits', 'ratelimit', 'screen', 'audit', 'route', 'redact'];
export const SWITCHABLE = ['acl', 'limits', 'ratelimit', 'screen', 'redact'];

export function parseOff(value) {
  const off = String(value || '').split(',').map((s) => s.trim()).filter(Boolean);
  const bad = off.filter((s) => !SWITCHABLE.includes(s));
  if (bad.length) throw new Error(`PIPELINE_OFF: cannot switch off ${bad.join(', ')} (allowed: ${SWITCHABLE.join(', ')})`);
  return off;
}

// Runs the inbound stages. Returns normally when the message may be routed; throws a
// POLICY_DENIED RpcError otherwise. Either way the outcome is in the audit log.
export async function runInbound(ctx) {
  const off = ctx.config.pipelineOff || [];
  const base = { type: 'pipeline', method: ctx.method, from: ctx.me.id, to: ctx.target.id, ...(ctx.task ? { taskId: ctx.task.id } : {}) };
  const passed = [];
  const skipped = [];
  for (const stage of INBOUND) {
    if (!stage.mandatory && off.includes(stage.name)) {
      skipped.push(stage.name);
      // A skipped limits stage still has to give the task a hop count.
      if (stage.name === 'limits') ctx.hops = ctx.task ? ctx.task.hops : 0;
      continue;
    }
    const v = await stage.run(ctx);
    if (v.verdict === 'deny') {
      await ctx.audit.record(ctx.wsId, { ...base, stage: stage.name, verdict: 'deny', rule: v.rule, detail: v.detail || v.reason });
      throw new RpcError(Err.POLICY_DENIED, `${v.reason} (${stage.name}: ${v.rule})`, { stage: stage.name, rule: v.rule });
    }
    if (v.verdict === 'flag') await ctx.audit.record(ctx.wsId, { ...base, stage: stage.name, verdict: 'flag', rule: v.rule, detail: v.detail });
    passed.push(stage.name);
  }
  // Stage 6, audit: what was accepted, by content hash and size, never the content.
  await ctx.audit.record(ctx.wsId, { ...base, stage: 'audit', verdict: 'allow', passed: passed.join(','), ...(skipped.length ? { skipped: skipped.join(',') } : {}), hops: ctx.hops, bytes: Buffer.byteLength(ctx.text ?? ''), sha256: sha256(ctx.text ?? '') });
}
