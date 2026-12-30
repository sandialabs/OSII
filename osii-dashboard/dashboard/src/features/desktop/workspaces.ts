import type { PickedFile } from "../../domain/fileSelection";

export type DesktopSelections = {
  folder: { path: string | null };
  files: { files: PickedFile[]; skipped: { path: string; reason: string }[]; directory: string | null };
};

export const workspaceNames = {
  legacy: "Legacy Documents",
  inventory: "Collection Inventory",
  business: "Business Intelligence",
} as const;

export type WorkspaceId = keyof typeof workspaceNames;
export type WorkspaceInfo = {
  workspace: WorkspaceId;
  library: string;
  route: string;
  inventoryOnly: boolean;
  example: { document: string; scan: string; collection: string } | null;
};

export const desktop = (window as Window & { osiiDesktop?: {
  welcomeTourPending?: () => Promise<boolean>;
  dismissWelcomeTour?: () => Promise<void>;
  workspaceInfo?: () => Promise<WorkspaceInfo>;
  switchWorkspace?: (id: WorkspaceId) => Promise<WorkspaceInfo>;
  openExample?: () => Promise<unknown>;
  chooseLibrary?: () => Promise<void>;
  pickSource?: <K extends keyof DesktopSelections>(kind: K) => Promise<DesktopSelections[K] | { error: string }>;
} }).osiiDesktop;
