import type { Register } from "claude-code";
import { isEasy } from "./classify";

const CHEAP_MODEL = "haiku";
// Switching models makes the cheap one re-read the whole context uncached, so past this size a switch costs more than it saves.
const MAX_CONTEXT_TOKENS = 60_000;

export const register: Register = (on) => {
  const routed = new Set<string>();

  on("turn.start", async ($, e, next) => {
    if (e.agentId === undefined && isEasy(e.text)) {
      const tokens = (await $.session.usage()).context.tokens ?? Infinity;
      if (tokens <= MAX_CONTEXT_TOKENS) {
        routed.add(e.turnId);
        $.ui.toast(`easy-router: ${CHEAP_MODEL} is answering this one`);
      }
    }
    return next(e);
  }).catch(($, e, next) => next(e));

  on("turn.step", async function* ($, e, next) {
    return yield* next(routed.has(e.turnId) ? { ...e, model: CHEAP_MODEL } : e);
  });

  on("turn.complete", ($, e, next) => {
    routed.delete(e.turnId);
    return next(e);
  });
};
