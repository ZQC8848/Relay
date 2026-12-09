// Task storage and the task state machine. A task is one question from one member to
// another member's Liaison; the hub owns it from creation to its terminal state.
//
// Stored at workspaces/<ws>/tasks/<id>. Works on either store backend.
import { State, TERMINAL, newId } from './a2a/protocol.js';

// Which states a task may move to. Terminal states have no exits.
const NEXT = {
  [State.SUBMITTED]: [State.WORKING, State.CANCELED, State.FAILED, State.REJECTED],
  [State.WORKING]: [State.COMPLETED, State.INPUT_REQUIRED, State.FAILED, State.REJECTED, State.CANCELED, State.SUBMITTED],
  [State.INPUT_REQUIRED]: [State.WORKING, State.SUBMITTED, State.CANCELED, State.REJECTED, State.FAILED],
};

export function canMove(from, to) {
  return (NEXT[from] || []).includes(to);
}

export function createTasks(store, clock) {
  const path = (wsId, id) => `workspaces/${wsId}/tasks/${id}`;
  return {
    async create(wsId, { from, to, message, hops, urgent = false }) {
      const id = newId();
      const contextId = message.contextId || newId();
      const at = clock.iso();
      const task = {
        id,
        contextId,
        from: from.id,
        fromName: from.name,
        fromKind: from.kind,
        to: to.id,
        toName: to.name,
        state: State.SUBMITTED,
        hops,
        turns: 1,
        createdAt: at,
        updatedAt: at,
        history: [{ ...message, contextId, taskId: id }],
        artifacts: [],
        dispatch: { attempts: 0 },
        ...(urgent ? { urgent: true } : {}),
      };
      await store.set(path(wsId, id), task);
      return task;
    },
    async get(wsId, id) {
      // Ids come from callers; anything that is not a plain id cannot be a document path.
      if (typeof id !== 'string' || !/^[A-Za-z0-9-]{8,64}$/.test(id)) return null;
      return store.get(path(wsId, id));
    },
    async save(wsId, task) {
      task.updatedAt = clock.iso();
      await store.set(path(wsId, task.id), task);
      return task;
    },
    // Moves a task to a new state, or throws if the state machine forbids it.
    async move(wsId, task, state, patch = {}) {
      if (TERMINAL.has(task.state)) throw new Error(`task ${task.id} is already ${task.state}`);
      if (!canMove(task.state, state)) throw new Error(`task ${task.id} cannot go from ${task.state} to ${state}`);
      Object.assign(task, patch, { state });
      return this.save(wsId, task);
    },
    async recent(wsId, limit = 300) {
      return store.list(`workspaces/${wsId}/tasks`, { orderBy: 'updatedAt', desc: true, limit });
    },
  };
}
