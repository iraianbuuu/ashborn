export type IsReady = boolean;
export type Original = string;

declare module "claude-code" {
  interface PluginState {
    "prompt-enhancer": { isReady: IsReady; original: Original };
  }
}
