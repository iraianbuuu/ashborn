const MAX_CHARS = 300;
const MAX_LINES = 3;
const QUESTION_START =
  /^(what|why|how|when|where|which|who|whose|is|are|was|were|does|do|did|can|could|should|would|will|explain|define|tell me)\b/i;
const ACTION =
  /\b(fix|implement|build|create|write|refactor|debug|deploy|commit|push|merge|install|uninstall|delete|remove|rename|migrate|update|change|add|edit|run|test|review|investigate|analy[sz]e|optimi[sz]e|set ?up|configure|generate|plan|design|scan|audit|check)\b/i;

export function isEasy(text: string): boolean {
  const t = text.trim();
  if (t === "" || t.length > MAX_CHARS || t.startsWith("/")) return false;
  if (t.split("\n").length > MAX_LINES || t.includes("```")) return false;
  if (ACTION.test(t)) return false;
  return t.endsWith("?") || QUESTION_START.test(t);
}
