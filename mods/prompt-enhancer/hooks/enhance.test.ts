import { expect, test } from "claude-code/testing";

test("/enhance sends Claude's last reply along and fills the box with the rewrite", async ($, on) => {
  const filled: string[] = [];
  let sentPrompt = "";
  on("command.register", () => ({ value: { command: "enhance" } }));
  on("session.start", (_, e) => ({ cwd: e.cwd }));
  on("session.root", () => ({ value: "/repo" }));
  on("env.get", () => ({ value: "/home" }));
  on("fs.exists", () => ({ value: false }));
  on("command.list", () => ({ value: [] }));
  on("session.messages", () => ({
    value: [{ role: "assistant", text: "Pick option 1 or 2." }],
  }));
  on("model.complete", (_, e) => {
    sentPrompt = String(e.prompt);
    return { value: { isAnswered: true, text: "  Clear prompt  ", usage: {} } };
  });
  on("prompt.fill", (_, e) => {
    filled.push(e.text);
    return { isFilled: true, text: e.text, cursor: 0 };
  });
  on("ui.toast", () => ({ value: undefined }));

  await $.session.start({
    cwd: "/repo",
    surface: "terminal",
    isInteractive: true,
  });
  const ran = await $.command.run({
    command: "enhance",
    args: "make login better",
  });
  expect(ran.text).toContain("Enhancing");
  await new Promise((resolve) => setTimeout(resolve, 50));
  expect(sentPrompt).toContain("Pick option 1 or 2.");
  expect(filled).toEqual(["Clear prompt"]);
});

test("/enhance with no text explains usage", async ($, on) => {
  on("command.register", () => ({ value: { command: "enhance" } }));
  on("session.start", (_, e) => ({ cwd: e.cwd }));
  await $.session.start({
    cwd: "/repo",
    surface: "terminal",
    isInteractive: true,
  });
  const ran = await $.command.run({ command: "enhance", args: "  " });
  expect(ran.text).toBe("Usage: /enhance <your prompt>");
});

test("an import line in ~/.claude/CLAUDE.md brings in the imported instructions", async ($, on) => {
  let system = "";
  const files: Record<string, string> = {
    "/home/.claude/CLAUDE.md": "@~/.ashborn/AGENTS.md\n# Claude Code only",
    "/home/.ashborn/AGENTS.md": "SHARED-RULES",
  };
  on("command.register", () => ({ value: { command: "enhance" } }));
  on("session.start", (_, e) => ({ cwd: e.cwd }));
  on("session.root", () => ({ value: "/repo" }));
  on("env.get", () => ({ value: "/home" }));
  on("fs.exists", (_, e) => ({ value: e.path in files }));
  on("fs.read", (_, e) => ({ value: files[e.path] ?? "" }));
  on("command.list", () => ({ value: [] }));
  on("session.messages", () => ({ value: [] }));
  on("model.complete", (_, e) => {
    system = JSON.stringify(e.system);
    return { value: { isAnswered: true, text: "KEEP", usage: {} } };
  });
  on("prompt.fill", (_, e) => ({ isFilled: true, text: e.text, cursor: 0 }));
  on("ui.toast", () => ({ value: undefined }));

  await $.session.start({
    cwd: "/repo",
    surface: "terminal",
    isInteractive: true,
  });
  await $.command.run({ command: "enhance", args: "make login better" });
  await new Promise((resolve) => setTimeout(resolve, 50));
  expect(system).toContain("SHARED-RULES");
  expect(system).toContain("# Claude Code only");
});
