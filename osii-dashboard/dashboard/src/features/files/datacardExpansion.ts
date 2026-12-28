export type JsonExpansionCommand = {
  version: number;
  expanded: boolean;
};

export function jsonNodeOpenForCommand(command: JsonExpansionCommand): boolean {
  return command.expanded;
}
