import { expect, test } from "claude-code/testing";
import { shouldCheck } from "./gate";

test("short replies, commands, shell lines and long prompts skip the check", () => {
  expect(shouldCheck("yes")).toBe(false);
  expect(shouldCheck("go with option 2")).toBe(true);
  expect(shouldCheck("/ponytail band off")).toBe(false);
  expect(shouldCheck("! git status here please")).toBe(false);
  expect(shouldCheck("x ".repeat(250))).toBe(false);
  expect(shouldCheck("make the login page better")).toBe(true);
});
