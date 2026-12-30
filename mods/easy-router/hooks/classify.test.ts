import { expect, test } from "claude-code/testing";
import { isEasy } from "./classify";

test("short questions are easy", () => {
  expect(isEasy("What does SRP mean?")).toBe(true);
  expect(isEasy("how do I list git worktrees")).toBe(true);
  expect(isEasy("Is port 3000 the default?")).toBe(true);
});

test("work, long text, code and commands are not easy", () => {
  expect(isEasy("Can you fix the login bug?")).toBe(false);
  expect(isEasy("Why does this fail?\n```\nerr\n```")).toBe(false);
  expect(isEasy("/ponytail band off")).toBe(false);
  expect(isEasy("Disable all the mods except the skin.")).toBe(false);
  expect(isEasy(`What is ${"x".repeat(400)}?`)).toBe(false);
  expect(isEasy("")).toBe(false);
});
