// A2A v1.0 over JSON-RPC, as much of it as the hub speaks. Field names and enum spellings
// follow the protocol's JSON form (camelCase, TASK_STATE_*, ROLE_*), checked against the
// official SDK's wire output.
import crypto from 'node:crypto';

export const State = {
  SUBMITTED: 'TASK_STATE_SUBMITTED',
  WORKING: 'TASK_STATE_WORKING',
  INPUT_REQUIRED: 'TASK_STATE_INPUT_REQUIRED',
  COMPLETED: 'TASK_STATE_COMPLETED',
  FAILED: 'TASK_STATE_FAILED',
  CANCELED: 'TASK_STATE_CANCELED',
  REJECTED: 'TASK_STATE_REJECTED',
};
export const TERMINAL = new Set([State.COMPLETED, State.FAILED, State.CANCELED, State.REJECTED]);

export const AGENT_CARD_PATH = '/.well-known/agent-card.json';
export const PROTOCOL_VERSION = '1.0';

// JSON-RPC and A2A error codes.
export const Err = {
  PARSE: { code: -32700, message: 'Invalid JSON payload', reason: 'PARSE_ERROR' },
  INVALID_REQUEST: { code: -32600, message: 'Request payload validation error', reason: 'INVALID_REQUEST' },
  METHOD_NOT_FOUND: { code: -32601, message: 'Method not found', reason: 'METHOD_NOT_FOUND' },
  INVALID_PARAMS: { code: -32602, message: 'Invalid parameters', reason: 'INVALID_PARAMS' },
  TASK_NOT_FOUND: { code: -32001, message: 'Task not found', reason: 'TASK_NOT_FOUND' },
  TASK_NOT_CANCELABLE: { code: -32002, message: 'Task cannot be canceled', reason: 'TASK_NOT_CANCELABLE' },
  UNSUPPORTED_OPERATION: { code: -32004, message: 'This operation is not supported', reason: 'UNSUPPORTED_OPERATION' },
  // Not an A2A code: the hub's policy pipeline refused the request. `metadata` names the stage and rule.
  POLICY_DENIED: { code: -32050, message: 'Request denied by hub policy', reason: 'POLICY_DENIED' },
};

export class RpcError extends Error {
  constructor(err, message, metadata = {}) {
    super(message || err.message);
    this.err = err;
    this.metadata = metadata;
  }
}

export const rpcResult = (id, result) => ({ jsonrpc: '2.0', id: id ?? null, result });
export function rpcError(id, e) {
  const err = e instanceof RpcError ? e.err : Err.INVALID_REQUEST;
  const metadata = Object.fromEntries(Object.entries(e.metadata || {}).map(([k, v]) => [k, String(v)]));
  return {
    jsonrpc: '2.0',
    id: id ?? null,
    error: { code: err.code, message: e.message || err.message, data: [{ '@type': 'type.googleapis.com/google.rpc.ErrorInfo', reason: err.reason, domain: 'a2a-protocol.org', metadata }] },
  };
}

export const newId = () => crypto.randomUUID();

export function agentMessage(task, text, metadata) {
  return { messageId: newId(), contextId: task.contextId, taskId: task.id, role: 'ROLE_AGENT', parts: [{ text }], ...(metadata ? { metadata } : {}) };
}

// All text of a message; null when it carries a part the hub does not relay.
export function messageText(message) {
  if (!message || !Array.isArray(message.parts) || !message.parts.length) return null;
  const texts = [];
  for (const p of message.parts) {
    if (typeof p?.text !== 'string') return null;
    texts.push(p.text);
  }
  return texts.join('\n');
}

// A stored task in the protocol's JSON form.
export function wireTask(t, { historyLength } = {}) {
  const history = historyLength === undefined ? t.history : historyLength > 0 ? t.history.slice(-historyLength) : [];
  return {
    id: t.id,
    contextId: t.contextId,
    status: { state: t.state, ...(t.statusMessage ? { message: t.statusMessage } : {}), timestamp: t.updatedAt },
    ...(t.artifacts?.length ? { artifacts: t.artifacts } : {}),
    ...(history.length ? { history } : {}),
    metadata: { relay: { from: t.fromName, to: t.toName, hops: t.hops, ...(t.approval ? { approval: { state: t.approval.state, scope: t.approval.scope } } : {}) } },
  };
}
