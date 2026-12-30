export type Assumption = {
  id: number;
  text: string;
  status: "open" | "right" | "wrong";
  isTold: boolean;
};

declare module "claude-code" {
  interface PluginState {
    assumptions: { list: Shaped<Assumption[]>; isExpanded: boolean };
  }
}
