import { atom, read, update } from "claude-code";
import type { EngineInterface, Register } from "claude-code";

const PANE = "assumptions";
const TOOL = "mcp__assumptions__note";
const MAX_KEPT = 100;

const RULE = `Assumptions: whenever you act on something the user did not state (a requirement, a value, a file or location, a behaviour, a scope boundary), call ${TOOL} once with that assumption in one short line, then carry on without waiting for an answer. Do not note things the user said or the code plainly shows.`;

// Change the tag when Assumption's fields change: it declines what an earlier version stored.
const list = atom({ plugin: "assumptions", key: "list" } as const, [], {
  shape: "list-1",
});
const isExpanded = atom(
  { plugin: "assumptions", key: "isExpanded" } as const,
  false,
);

const open = ($: EngineInterface) =>
  $.ui.open({ id: PANE, title: "Assumptions" });

async function judge(
  $: EngineInterface,
  id: number,
  status: "right" | "wrong",
) {
  await update($, list, (all) =>
    all.map((a) => (a.id === id ? { ...a, status } : a)),
  );
}

export const register: Register = (on) => {
  on("session.start", async ($, e, next) => {
    await $.tool.register({
      name: "note",
      description:
        "Record one assumption you are making that the user did not state, so they can confirm or correct it.",
      inputSchema: {
        type: "object",
        properties: {
          assumption: {
            type: "string",
            description: "The assumption, one short line.",
          },
        },
        required: ["assumption"],
      },
      isDeferred: false,
    });
    await $.command.register({
      name: "assumptions",
      description: "Show the assumptions Claude has noted",
    });
    return next(e);
  });

  on("prompt.compose", async ($, e, next) => {
    const composed = await next(e);
    return {
      ...composed,
      sections: [
        ...composed.sections,
        { id: "assumptions:rule", text: RULE, scope: "session" },
      ],
    };
  }).catch(($, e, next) => next(e));

  on("tool.call", { tool: TOOL }, async ($, e) => {
    const text = String(
      (e as { assumption?: unknown }).assumption ?? "",
    ).trim();
    if (text === "")
      return { result: "Nothing recorded: the assumption was empty." };
    const before = await read($, list);
    const id = (before.at(-1)?.id ?? 0) + 1;
    await update($, list, (all) =>
      [...all, { id, text, status: "open" as const, isTold: false }].slice(
        -MAX_KEPT,
      ),
    );
    if (!before.some((a) => a.status === "open")) void open($);
    return { result: "Noted. Continue; the user will confirm or correct it." };
  });

  on("command.run", { command: "assumptions" }, async ($) => {
    await open($);
    return { text: "Assumptions pane opened." };
  });

  // Verdicts the user gave since the last prompt travel with the next one, unseen in the transcript.
  on("prompt.submit", async ($, e, next) => {
    const judged = (await read($, list)).filter(
      (a) => a.status !== "open" && !a.isTold,
    );
    if (judged.length === 0) return next(e);
    await update($, list, (all) =>
      all.map((a) => (a.status !== "open" ? { ...a, isTold: true } : a)),
    );
    const lines = judged.map(
      (a) => `- ${a.status === "right" ? "Confirmed" : "Wrong"}: ${a.text}`,
    );
    return next({
      ...e,
      context: [
        ...(e.context ?? []),
        `The user reviewed your assumptions:\n${lines.join("\n")}`,
      ],
    });
  }).catch(($, e, next) => next(e));

  on("ui.render", { component: "Pane", requestId: PANE }, async ($, e) => {
    const { Box, Button, Text } = $.ui.resolve(e);
    const pending = (await read($, list)).filter((a) => a.status === "open");
    const expanded = await read($, isExpanded);
    const toggle = () => update($, isExpanded, (v) => !v);

    if (!expanded) {
      return (
        <Box flexDirection="column">
          <Text dimColor>
            {pending.length} open{" "}
            {pending.length === 1 ? "assumption" : "assumptions"}
          </Text>
          <Button key="show" label="Show" onPress={toggle} />
        </Box>
      );
    }
    return (
      <Box flexDirection="column">
        <Button key="hide" label="Hide" onPress={toggle} />
        {pending.length === 0 && <Text dimColor>No open assumptions.</Text>}
        {pending.map((a) => (
          <Box flexDirection="column">
            <Text>• {a.text}</Text>
            <Box>
              <Button
                key={`right-${a.id}`}
                label="Right"
                onPress={() => judge($, a.id, "right")}
              />
              <Button
                key={`wrong-${a.id}`}
                label="Wrong"
                onPress={async () => {
                  await judge($, a.id, "wrong");
                  await $.prompt.fill({
                    text: `Your assumption "${a.text}" was wrong: `,
                  });
                }}
              />
            </Box>
          </Box>
        ))}
      </Box>
    );
  });
};
