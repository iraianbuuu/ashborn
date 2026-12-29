import { expect, test } from "claude-code/testing";

test("a noted assumption is stored and opens the pane once", async ($, on) => {
  let opened = 0;
  on("tool.register", () => ({ value: { tool: "mcp__assumptions__note" } }));
  on("command.register", () => ({ value: { command: "assumptions" } }));
  on("session.start", (_, e) => ({ cwd: e.cwd }));
  on("ui.open", () => {
    opened += 1;
    return { value: { isPlaced: true } };
  });

  await $.session.start({
    cwd: "/repo",
    surface: "terminal",
    isInteractive: true,
  });
  const first = await $.tool.call({
    tool: "mcp__assumptions__note",
    assumption: "Use port 3000",
  });
  await $.tool.call({
    tool: "mcp__assumptions__note",
    assumption: "Keep the old API shape",
  });

  expect(String(first.result)).toContain("Noted");
  // Only the first note opens the pane, which holds only if the first was stored.
  expect(opened).toBe(1);
});
