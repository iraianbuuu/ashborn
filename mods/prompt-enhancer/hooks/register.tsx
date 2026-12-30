import { atom, read, update } from "claude-code";
import type { EngineInterface, Register } from "claude-code";
import { shouldCheck } from "./gate";

const MODEL = "haiku";
const MAX_FILE_CHARS = 6_000;
const MAX_DESCRIPTION_CHARS = 50;
const KEEP = "KEEP";
const SHARED_IMPORT = "@~/.ashborn/AGENTS.md";
const MAX_REPLY_CHARS = 1_500;

const SYSTEM = `You rewrite a developer's short, vague request into a clear prompt for Claude Code.
Rules:
- If the request is already clear and specific enough to act on, reply with exactly ${KEEP} and nothing else.
- The request may answer the assistant's last message, given as <last_reply>. If it makes sense as a reply to that message (choosing an option, approving, correcting, following up), reply with exactly ${KEEP}.
- Keep the developer's intent and scope exactly. Never add features, requirements or business rules they did not ask for.
- Make it specific: name the goal, the likely area of the codebase if the instructions make it obvious, and what "done" looks like.
- Mention a skill or slash command from the list only when it clearly fits the request.
- Follow the project instructions where they bear on the request; do not restate them wholesale.
- Write in the developer's voice, first person, plain text. Output only the rewritten prompt.`;

const isReady = atom(
  { plugin: "prompt-enhancer", key: "isReady" } as const,
  false,
);
const original = atom(
  { plugin: "prompt-enhancer", key: "original" } as const,
  "",
);

async function readCapped($: EngineInterface, path: string): Promise<string> {
  if (!(await $.fs.exists(path))) return "";
  const text = await $.fs.read(path);
  return typeof text === "string" ? text.slice(0, MAX_FILE_CHARS) : "";
}

async function context($: EngineInterface): Promise<string> {
  const root = await $.session.root();
  const home = (await $.env.get("HOME")) ?? "";
  const [project, own, commands] = await Promise.all([
    readCapped($, `${root}/CLAUDE.md`),
    readCapped($, `${home}/.claude/CLAUDE.md`),
    $.command.list(),
  ]);
  // fs.read returns the import line as text, so the imported file is read here.
  const global = own.includes(SHARED_IMPORT)
    ? `${await readCapped($, `${home}/.ashborn/AGENTS.md`)}\n${own}`
    : own;
  const skills = commands
    .map((c) => `/${c.name}: ${c.description.slice(0, MAX_DESCRIPTION_CHARS)}`)
    .join("\n");
  return `<project_instructions>\n${project}\n</project_instructions>\n<global_instructions>\n${global}\n</global_instructions>\n<skills_and_commands>\n${skills}\n</skills_and_commands>`;
}

async function lastReply($: EngineInterface): Promise<string> {
  const rows = await $.session.messages();
  for (let i = rows.length - 1; i >= 0; i -= 1) {
    const row = rows[i];
    if (row?.role === "assistant" && row.text.trim() !== "")
      return row.text.slice(-MAX_REPLY_CHARS);
  }
  return "";
}

/** The rewrite, or null when the request is already clear or the model did not answer. */
async function rewrite(
  $: EngineInterface,
  draft: string,
  timeoutMs: number,
): Promise<string | null> {
  const r = await $.model.complete({
    model: MODEL,
    system: [{ text: SYSTEM }, { text: await context($), cache: true }],
    prompt: `<last_reply>\n${await lastReply($)}\n</last_reply>\n<request>\n${draft}\n</request>`,
    maxTokens: 500,
    timeoutMs,
  });
  if (!r.isAnswered) return null;
  const text = r.text.trim();
  return text === "" || text === KEEP ? null : text;
}

async function offer($: EngineInterface, draft: string, enhanced: string) {
  await update($, original, () => draft);
  await $.prompt.fill({ text: enhanced });
  await update($, isReady, () => true);
}

export const register: Register = (on) => {
  on("session.start", async ($, e, next) => {
    await $.command.register({
      name: "enhance",
      description:
        "Rewrite a prompt with project context, then review and Send",
    });
    return next(e);
  });

  on("command.run", { command: "enhance" }, ($, e) => {
    const draft = e.args.trim();
    if (draft === "") return { text: "Usage: /enhance <your prompt>" };
    // The box is cleared once the command returns, so the rewrite fills it afterwards.
    void rewrite($, draft, 60_000)
      .then(async (enhanced) => {
        if (enhanced === null) await $.prompt.fill({ text: draft });
        else await offer($, draft, enhanced);
      })
      .catch(() => $.ui.toast("prompt-enhancer: enhancing failed"));
    return { text: `Enhancing with ${MODEL}...` };
  });

  on("prompt.submit", async ($, e, next) => {
    if (await read($, isReady)) {
      await update($, isReady, () => false);
      return next(e);
    }
    if (
      e.command !== undefined ||
      e.origin?.kind !== "composer" ||
      !shouldCheck(e.text)
    )
      return next(e);
    const enhanced = await rewrite($, e.text, 15_000);
    if (enhanced === null) return next(e);
    // The dropped prompt leaves the box, so the rewrite is put there just after.
    await $.clock.after(100, () => offer($, e.text, enhanced));
    return {
      drop: "prompt-enhancer: rewrote your prompt. Review it in the box, then Send or press Enter.",
    };
  }).catch(($, e, next) => next(e));

  on("ui.render", { component: "AbovePrompt" }, async ($, e, next) => {
    if (e.props.hasSurvey || !(await read($, isReady))) return next(e);
    const { Box, Button, Text } = $.ui.resolve(e);
    const send = async () => {
      const box = await $.prompt.read();
      if (box.text.trim() === "") return;
      await $.prompt.fill({ text: "" });
      await update($, isReady, () => false);
      await $.prompt.submit({ text: box.text, asUser: true });
    };
    const restore = async () => {
      await $.prompt.fill({ text: await read($, original) });
    };
    return (
      <Box>
        <Text dimColor>
          Enhanced prompt is in the box. Edit it if needed, then{" "}
        </Text>
        <Button key="send" label="Send" onPress={send} />
        <Button key="original" label="Original" onPress={restore} />
      </Box>
    );
  });
};
