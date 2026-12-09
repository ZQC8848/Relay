// The A2A gateway: the hub as the A2A server every caller talks to.
//
//   POST /a2a/<ws>/<member>          JSON-RPC: SendMessage, SendStreamingMessage, GetTask, CancelTask
//   GET  /a2a/<ws>/<member>/.well-known/agent-card.json
//
// A new message runs the inbound pipeline, becomes a stored task, and is dispatched to the
// target's Liaison (stage 7, route). The Liaison's reply is redacted (stage 8) and mapped
// onto the hub's task. A task that needs its owner's approval waits here, in the hub, until
// the owner decides through the approvals API or a Discord button; see
// .ai/decisions/hub-owns-tasks.md. What the Liaison may answer without asking is the
// owner's disclosure policy (../policy.js), which rides along with every dispatch.
import { Err, RpcError, State, TERMINAL, agentMessage, messageText, newId, rpcError, rpcResult, wireTask } from './protocol.js';
import { buildCard } from './cards.js';
import { runInbound } from '../pipeline/index.js';
import { redactParts } from '../pipeline/redact.js';
import { screenText } from '../pipeline/screen.js';
import { NEVER, SCOPES } from '../policy.js';

const DEFAULTS = { approvalTtlHours: 72, taskTtlHours: 72 };

const QUIET = { enabled: false, approval: async () => false, asker: async () => false };

export function createGateway({ store, clock, audit, tasks, config, sendToLiaison, policies, notify = QUIET }) {
  const settings = { ...DEFAULTS, ...config };
  const liaisonOf = (wsId, memberId) => store.get(`workspaces/${wsId}/liaisons/${memberId}`);

  async function target(ws, wsId, memberId) {
    if (!ws.members?.[memberId]) return null;
    const member = await store.get(`members/${memberId}`);
    if (!member || member.revoked) return null;
    return { member: { id: memberId, name: ws.members[memberId], acl: member.acl }, liaison: await liaisonOf(wsId, memberId) };
  }

  async function card({ ws, wsId, memberId, publicUrl }) {
    const t = await target(ws, wsId, memberId);
    if (!t?.liaison) return null;
    return buildCard({ publicUrl, wsId, member: t.member, liaison: t.liaison });
  }

  // ---------------------------------------------------------------- route and redact

  // One Liaison run for this task. Leaves the task in whatever state the run produced, or
  // back at submitted with a retry time when the Liaison could not be reached.
  async function dispatch(wsId, task) {
    const liaison = await liaisonOf(wsId, task.to);
    const userTexts = task.history.filter((m) => m.role === 'ROLE_USER').map((m) => messageText(m) ?? '');
    const decided = task.approval && task.approval.state !== 'pending' ? task.approval : null;
    const relay = {
      taskId: task.id,
      hops: task.hops,
      from: { id: task.from, name: task.fromName, kind: task.fromKind },
      policy: await policies.forAsker(wsId, task.to, task.from),
      // The owner asking their own Liaison: a research request, which the Liaison may take
      // to teammates. A Liaison asking under its owner's id does not count.
      ...(task.from === task.to && task.fromKind === 'person' ? { self: true } : {}),
      ...(decided ? { decision: { kind: decided.state === 'approved' ? 'grant' : 'deny', scope: decided.scope, approvalId: decided.id } } : {}),
      ...(userTexts.length > 1 ? { followUps: userTexts.slice(1) } : {}),
    };
    if (task.state !== State.WORKING) await tasks.move(wsId, task, State.WORKING, { statusMessage: null });
    await audit.record(wsId, { type: 'task', stage: 'route', verdict: 'allow', event: 'dispatched', taskId: task.id, from: task.from, to: task.to, attempt: task.dispatch.attempts + 1, ...(relay.decision ? { decision: relay.decision.kind } : {}) });

    let result;
    try {
      if (!liaison?.url) throw new Error('no Liaison registered');
      result = await sendToLiaison(liaison.url, { text: userTexts[0], relay });
    } catch (e) {
      const attempts = task.dispatch.attempts + 1;
      const waitMin = Math.min(60, 2 ** (attempts - 1));
      await tasks.move(wsId, task, State.SUBMITTED, { dispatch: { attempts, lastError: String(e.message).slice(0, 200), nextAt: new Date(clock.now() + waitMin * 60_000).toISOString() } });
      await audit.record(wsId, { type: 'task', stage: 'route', verdict: 'retry', event: 'liaison-unreachable', taskId: task.id, to: task.to, attempt: attempts, detail: task.dispatch.lastError });
      return task;
    }
    task.dispatch = { attempts: task.dispatch.attempts + 1 };

    const lt = result.task ?? { status: { state: State.COMPLETED }, artifacts: [{ artifactId: newId(), name: 'answer', parts: result.message.parts }] };
    const artifacts = (lt.artifacts || []).map((a) => ({ artifactId: a.artifactId || newId(), ...(a.name ? { name: a.name } : {}), parts: (a.parts || []).filter((p) => typeof p.text === 'string').map((p) => ({ text: p.text })) }));
    const said = lt.status?.message;
    const saidText = said ? { parts: [{ text: messageText(said) ?? '' }] } : null;

    if (!(settings.pipelineOff || []).includes('redact')) {
      const found = redactParts(artifacts, saidText ? [saidText] : []);
      if (Object.keys(found).length) await audit.record(wsId, { type: 'pipeline', stage: 'redact', verdict: 'redact', taskId: task.id, from: task.to, to: task.from, detail: Object.entries(found).map(([k, n]) => `${k}×${n}`).join(', ') });
    }
    const text = saidText?.parts[0].text || '';
    const state = lt.status?.state;

    if (state === State.COMPLETED) {
      await tasks.move(wsId, task, State.COMPLETED, { artifacts, statusMessage: null });
    } else if (state === State.INPUT_REQUIRED) {
      const ask = said?.metadata?.relay?.approval;
      if (ask && typeof ask.scope === 'string' && ask.scope) {
        if (decided) {
          await tasks.move(wsId, task, State.FAILED, { statusMessage: agentMessage(task, `${task.toName}'s Liaison asked for approval again after a decision was made.`) });
        } else {
          const approval = { id: newId(), scope: ask.scope.slice(0, 80), reason: String(ask.reason || text).slice(0, 300), state: 'pending', requestedAt: clock.iso(), expiresAt: new Date(clock.now() + settings.approvalTtlHours * 3_600_000).toISOString() };
          await tasks.move(wsId, task, State.INPUT_REQUIRED, { approval, inputKind: 'approval', statusMessage: agentMessage(task, `Waiting for ${task.toName} to approve: ${approval.reason}`) });
          await audit.record(wsId, { type: 'approval', verdict: 'pending', taskId: task.id, from: task.from, to: task.to, scope: approval.scope, expiresAt: approval.expiresAt, ...(task.urgent ? { urgent: true } : {}) });
          // Urgent requests reach the owner now. The rest wait for the next digest.
          if (task.urgent && (await notify.approval(wsId, task))) {
            task.approval.notifiedAt = clock.iso();
            await tasks.save(wsId, task);
          }
        }
      } else {
        await tasks.move(wsId, task, State.INPUT_REQUIRED, { inputKind: 'clarification', statusMessage: agentMessage(task, text || 'More information is needed.') });
      }
    } else if (state === State.REJECTED) {
      const refused = said?.metadata?.relay?.refusal?.scope;
      if (typeof refused === 'string') await audit.record(wsId, { type: 'policy', verdict: 'refuse', taskId: task.id, from: task.from, to: task.to, scope: refused.slice(0, 80) });
      await tasks.move(wsId, task, State.REJECTED, { statusMessage: agentMessage(task, text || 'The Liaison declined this request.') });
    } else {
      await tasks.move(wsId, task, State.FAILED, { statusMessage: agentMessage(task, text || `The Liaison did not finish (${state || 'no state'}).`) });
    }
    await audit.record(wsId, { type: 'task', event: 'state', taskId: task.id, from: task.from, to: task.to, state: task.state });
    return task;
  }

  // ---------------------------------------------------------------- methods

  // Validates and admits a message. Returns the stored task and whether it still needs a Liaison run.
  async function admit({ method, params, me, ws, wsId, targetId }) {
    const m = params?.message;
    if (!m || typeof m !== 'object' || !Array.isArray(m.parts)) throw new RpcError(Err.INVALID_PARAMS, 'params.message with parts is required');
    if (m.role && m.role !== 'ROLE_USER') throw new RpcError(Err.INVALID_PARAMS, 'message.role must be ROLE_USER');
    const t = await target(ws, wsId, targetId);
    if (!t) throw new RpcError(Err.INVALID_PARAMS, 'no such member in this workspace');
    const message = { messageId: typeof m.messageId === 'string' ? m.messageId.slice(0, 100) : newId(), role: 'ROLE_USER', parts: m.parts, ...(m.contextId ? { contextId: String(m.contextId).slice(0, 100) } : {}), ...(m.metadata && typeof m.metadata === 'object' ? { metadata: structuredClone(m.metadata) } : {}) };

    let task = null;
    if (m.taskId) {
      task = await tasks.get(wsId, m.taskId);
      // Same answer for "no such task" and "not yours", so ids cannot be probed.
      if (!task || task.from !== me.id || task.to !== targetId) throw new RpcError(Err.TASK_NOT_FOUND);
      if (TERMINAL.has(task.state)) throw new RpcError(Err.UNSUPPORTED_OPERATION, 'the task is finished; start a new one');
      if (task.state !== State.INPUT_REQUIRED) throw new RpcError(Err.UNSUPPORTED_OPERATION, 'the task is not waiting for input');
    }
    const ctx = { store, clock, audit, tasks, config: settings, method, me, ws, wsId, target: t.member, liaison: t.liaison, message, text: messageText(message), task };
    await runInbound(ctx);
    message.parts = [{ text: ctx.text }];
    if (message.metadata && !Object.keys(message.metadata).length) delete message.metadata;

    if (!task) {
      // The asker may mark a question urgent; it changes when the owner hears of an approval
      // request, nothing else.
      const urgent = m.metadata?.urgent === true;
      task = await tasks.create(wsId, { from: ctx.from, to: t.member, message, hops: ctx.hops, urgent });
      await audit.record(wsId, { type: 'task', event: 'created', taskId: task.id, from: task.from, to: task.to, hops: task.hops });
      return { task, run: true };
    }
    if (task.statusMessage) task.history.push(task.statusMessage);
    task.history.push({ ...message, contextId: task.contextId, taskId: task.id });
    task.turns += 1;
    if (task.approval?.state === 'pending') {
      // A note from the asker is recorded, but it is not a decision and starts no run.
      task.statusMessage = agentMessage(task, `Still waiting for ${task.toName} to approve; your note was added.`);
      await tasks.save(wsId, task);
      await audit.record(wsId, { type: 'task', event: 'note-held', taskId: task.id, from: task.from, to: task.to });
      return { task, run: false };
    }
    await tasks.save(wsId, task);
    return { task, run: true };
  }

  async function readable(me, wsId, targetId, id) {
    const task = await tasks.get(wsId, id);
    if (!task || task.from !== me.id || task.to !== targetId) throw new RpcError(Err.TASK_NOT_FOUND);
    return task;
  }

  // A finished task handed back to its asker has been seen. One that finishes later (after an
  // approval, or a retry) has not, and is offered to the asker's next session; see `mine`.
  async function shown(wsId, task) {
    if (TERMINAL.has(task.state) && !task.seenAt) {
      task.seenAt = clock.iso();
      await tasks.save(wsId, task);
    }
    return task;
  }

  // The caller's own questions, newest first: those they asked and those their Liaison
  // asked for them. `unseen` keeps only finished ones nobody has been shown; `mark` marks
  // them shown. An answer that trips the screening rules is listed without its text.
  async function mine(me, wsId, { unseen = false, mark = false, limit = 30 } = {}) {
    const rows = [];
    for (const task of await tasks.recent(wsId)) {
      if (task.from !== me.id) continue;
      const done = TERMINAL.has(task.state);
      if (unseen && (!done || task.seenAt)) continue;
      const answer = task.artifacts?.find((a) => a.name === 'answer') ?? task.artifacts?.[0];
      const text = answer ? answer.parts.map((p) => p.text).join('\n') : (messageText(task.statusMessage ?? {}) ?? '');
      const hits = screenText(text);
      rows.push({ taskId: task.id, to: task.toName, toId: task.to, by: task.fromKind === 'liaison' ? 'your Liaison' : 'you', state: task.state, question: (messageText(task.history[0]) ?? '').slice(0, 300),
        createdAt: task.createdAt, updatedAt: task.updatedAt, seen: Boolean(task.seenAt), ...(done ? (hits.length ? { held: hits } : { answer: text.slice(0, 2000) }) : {}) });
      if (mark && done && !task.seenAt) {
        task.seenAt = clock.iso();
        await tasks.save(wsId, task);
      }
      if (rows.length >= limit) break;
    }
    return { tasks: rows };
  }

  const methods = {
    async SendMessage(a) {
      const { task, run } = await admit(a);
      return { task: wireTask(await shown(a.wsId, run ? await dispatch(a.wsId, task) : task)) };
    },
    async GetTask({ params, me, wsId, targetId }) {
      const n = params?.historyLength;
      return wireTask(await shown(wsId, await readable(me, wsId, targetId, params?.id)), Number.isInteger(n) ? { historyLength: n } : {});
    },
    async CancelTask({ params, me, wsId, targetId }) {
      const task = await readable(me, wsId, targetId, params?.id);
      if (TERMINAL.has(task.state)) throw new RpcError(Err.TASK_NOT_CANCELABLE);
      if (task.approval?.state === 'pending') task.approval.state = 'withdrawn';
      await tasks.move(wsId, task, State.CANCELED, { statusMessage: null });
      await audit.record(wsId, { type: 'task', event: 'state', taskId: task.id, from: task.from, to: task.to, state: task.state });
      return wireTask(task);
    },
  };

  // Handles one JSON-RPC request and writes the HTTP response (JSON, or SSE for streaming).
  async function rpc(res, body, who) {
    const json = (obj) => {
      res.writeHead(200, { 'content-type': 'application/json' });
      res.end(JSON.stringify(obj));
    };
    const id = body?.id;
    try {
      if (!body || body.jsonrpc !== '2.0' || typeof body.method !== 'string') throw new RpcError(Err.INVALID_REQUEST);
      const args = { method: body.method, params: body.params, ...who };
      if (body.method === 'SendStreamingMessage') {
        const { task, run } = await admit(args); // a policy denial is a plain JSON error, before any stream starts
        res.writeHead(200, { 'content-type': 'text/event-stream; charset=utf-8', 'cache-control': 'no-store', 'x-accel-buffering': 'no' });
        const emit = (result) => res.write(`data: ${JSON.stringify(rpcResult(id, result))}\n\n`);
        emit({ task: wireTask(task) });
        if (run) {
          emit({ statusUpdate: { taskId: task.id, contextId: task.contextId, status: { state: State.WORKING, timestamp: clock.iso() } } });
          await dispatch(who.wsId, task);
          for (const artifact of task.artifacts) emit({ artifactUpdate: { taskId: task.id, contextId: task.contextId, artifact } });
          emit({ statusUpdate: { taskId: task.id, contextId: task.contextId, status: wireTask(task).status } });
        }
        return res.end();
      }
      if (!methods[body.method]) throw new RpcError(Err.METHOD_NOT_FOUND, `the hub does not implement ${body.method}`);
      return json(rpcResult(id, await methods[body.method](args)));
    } catch (e) {
      if (!(e instanceof RpcError)) console.error(e);
      if (res.headersSent) return res.end();
      return json(rpcError(id, e instanceof RpcError ? e : new RpcError(Err.INVALID_REQUEST, 'internal error')));
    }
  }

  // ---------------------------------------------------------------- approvals

  const approvals = {
    async list(me, wsId) {
      const rows = (await tasks.recent(wsId)).filter((t) => t.to === me.id && t.state === State.INPUT_REQUIRED && t.approval?.state === 'pending');
      return rows.map((t) => ({ taskId: t.id, from: t.fromName, question: (messageText(t.history[0]) ?? '').slice(0, 500), scope: t.approval.scope, reason: t.approval.reason, requestedAt: t.approval.requestedAt, expiresAt: t.approval.expiresAt }));
    },
    // Returns { status, body }. Only the member in person may decide: not their Liaison, not the asker.
    //
    // `rule` turns an approval into a standing rule, in two steps so that one click cannot
    // do it: 'propose' records a proposal and decides nothing; 'confirm' with that
    // proposal's id creates the rule and approves. `defer` answers as soon as the decision
    // is recorded and lets the Liaison run finish afterwards (Discord allows three seconds).
    async decide(me, wsId, taskId, decision, { rule, proposal, defer = false } = {}) {
      const task = await tasks.get(wsId, taskId);
      if (!task || task.to !== me.id) return { status: 404, body: { error: 'no such approval request' } };
      if (me.kind !== 'person') {
        await audit.record(wsId, { type: 'approval', verdict: 'deny', rule: 'not-a-person', taskId: task.id, from: me.id, to: task.to, detail: 'a Liaison credential tried to decide an approval' });
        return { status: 403, body: { error: 'approvals are decided by the member in person, not by a Liaison' } };
      }
      if (decision !== 'approve' && decision !== 'deny') return { status: 400, body: { error: 'decision must be approve or deny' } };
      if (rule !== undefined && (!['propose', 'confirm'].includes(rule) || decision !== 'approve')) return { status: 400, body: { error: 'rule must be propose or confirm, with decision approve' } };
      if (task.state !== State.INPUT_REQUIRED || task.approval?.state !== 'pending') return { status: 409, body: { error: 'this request is no longer waiting for a decision' } };
      if (task.approval.expiresAt < clock.iso()) {
        await expire(wsId, task);
        return { status: 409, body: { error: 'this request has expired' } };
      }
      if (rule && (!SCOPES.includes(task.approval.scope) || task.approval.scope === NEVER)) return { status: 400, body: { error: `no rule can allow the ${task.approval.scope} scope` } };
      if (rule === 'propose') {
        task.approval.proposal = { id: newId().slice(0, 8), at: clock.iso() };
        await tasks.save(wsId, task);
        return { status: 200, body: { taskId: task.id, state: task.state, proposal: { id: task.approval.proposal.id, scope: task.approval.scope, asker: task.from, askerName: task.fromName } } };
      }
      let made = null;
      if (rule === 'confirm') {
        if (!task.approval.proposal || task.approval.proposal.id !== proposal) return { status: 409, body: { error: 'confirm the rule that was proposed for this request; propose it first' } };
        made = await policies.addRule(wsId, me.id, { scope: task.approval.scope, asker: task.from, askerName: task.fromName, fromTask: task.id });
        await audit.record(wsId, { type: 'policy', verdict: 'rule-added', from: me.id, to: task.from, scope: made.scope, ruleId: made.id, taskId: task.id, via: me.via ?? 'api' });
      }
      Object.assign(task.approval, { state: decision === 'approve' ? 'approved' : 'denied', decidedBy: me.id, decidedAt: clock.iso(), via: me.via ?? 'api' });
      await tasks.save(wsId, task);
      await audit.record(wsId, { type: 'approval', verdict: decision, taskId: task.id, from: task.from, to: task.to, scope: task.approval.scope, decidedBy: me.id, via: me.via ?? 'api' });
      const body = () => ({ taskId: task.id, state: task.state, approval: { state: task.approval.state, scope: task.approval.scope }, ...(made ? { rule: made } : {}) });
      const finish = async () => {
        await dispatch(wsId, task);
        await notify.asker(wsId, task, `${task.toName} ${decision === 'approve' ? 'approved' : 'declined'} your question to their Liaison. It is now ${task.state.replace('TASK_STATE_', '').toLowerCase().replace('_', ' ')}: \`qca2a task ${task.id}\``);
      };
      if (!defer) {
        await finish();
        return { status: 200, body: body() };
      }
      // Parked as submitted with a retry time, so the sweep finishes it if this process stops first.
      await tasks.move(wsId, task, State.SUBMITTED, { dispatch: { ...task.dispatch, nextAt: new Date(clock.now() + 2 * 60_000).toISOString() } });
      const reply = { status: 200, body: body() };
      finish().catch((e) => console.error(e));
      return reply;
    },
  };

  async function expire(wsId, task) {
    task.approval.state = 'expired';
    await tasks.move(wsId, task, State.REJECTED, { statusMessage: agentMessage(task, `${task.toName} did not answer the approval request in time.`) });
    await audit.record(wsId, { type: 'approval', verdict: 'expired', taskId: task.id, from: task.from, to: task.to, scope: task.approval.scope });
    await notify.asker(wsId, task, `Your question to ${task.toName}'s Liaison expired: ${task.toName} did not answer the approval request in time. Ask again if you still need it.`);
  }

  // Housekeeping, run on a schedule: expire unanswered approvals, retry Liaisons that were
  // unreachable, and give up on tasks that outlived their time limit. All on the hub clock.
  async function sweep() {
    const out = { expired: 0, retried: 0, failed: 0 };
    const nowIso = clock.iso();
    for (const ws of await store.list('workspaces', { limit: 200 })) {
      for (const task of await tasks.recent(ws.id)) {
        if (task.state === State.INPUT_REQUIRED && task.approval?.state === 'pending' && task.approval.expiresAt < nowIso) {
          await expire(ws.id, task);
          out.expired++;
        } else if (task.state === State.SUBMITTED && task.dispatch?.nextAt && task.dispatch.nextAt <= nowIso) {
          if (Date.parse(task.createdAt) + settings.taskTtlHours * 3_600_000 < clock.now()) {
            await tasks.move(ws.id, task, State.FAILED, { statusMessage: agentMessage(task, `${task.toName}'s Liaison could not be reached.`) });
            await audit.record(ws.id, { type: 'task', event: 'state', taskId: task.id, from: task.from, to: task.to, state: task.state });
            out.failed++;
          } else {
            await dispatch(ws.id, task);
            out.retried++;
          }
        }
      }
    }
    return out;
  }

  // The approval queue, pushed: every request its owner has not been shown yet. Run at the
  // owner's start of day (a scheduler calls POST /admin/digest).
  async function digest({ to, wsId } = {}) {
    const out = { sent: 0, waiting: 0 };
    for (const ws of await store.list('workspaces', { limit: 200 })) {
      if (wsId && ws.id !== wsId) continue;
      for (const task of await tasks.recent(ws.id)) {
        if (to && task.to !== to) continue;
        if (task.state !== State.INPUT_REQUIRED || task.approval?.state !== 'pending' || task.approval.notifiedAt) continue;
        if (await notify.approval(ws.id, task)) {
          task.approval.notifiedAt = clock.iso();
          await tasks.save(ws.id, task);
          out.sent++;
        } else out.waiting++;
      }
    }
    return out;
  }

  return { card, rpc, approvals, sweep, digest, mine };
}
