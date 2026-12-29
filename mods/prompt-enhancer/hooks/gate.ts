const MIN_WORDS = 4;
const MAX_CHARS = 400;

/** Whether a typed prompt is worth an automatic check: not a short reply, not already detailed. */
export function shouldCheck(text: string): boolean {
  const t = text.trim();
  if (t.startsWith("/") || t.startsWith("!") || t.length > MAX_CHARS)
    return false;
  return t.split(/\s+/).length >= MIN_WORDS;
}
