export interface NavItem {
  label: string;
  href: string;
  description: string;
  iconName:
    | "projects"
    | "chat"
    | "website"
    | "documents"
    | "workspaces"
    | "tools"
    | "history"
    | "settings";
}

export const PRIMARY_NAV_ITEMS: NavItem[] = [
  {
    label: "Projects",
    href: "/projects",
    description: "Manage isolated business website projects",
    iconName: "projects",
  },
  {
    label: "Chat",
    href: "/chat",
    description: "Multi-turn local conversation powered by Ollama",
    iconName: "chat",
  },
  {
    label: "Website Analyzer",
    href: "/website-analyzer",
    description: "Approval-gated public website fetch and local AI intelligence reports",
    iconName: "website",
  },
  {
    label: "Documents",
    href: "/files",
    description: "Scoped read-only local workspace browser and text previews",
    iconName: "documents",
  },
  {
    label: "Workspaces",
    href: "/tasks",
    description: "Structured plans, execution progress, approvals, and results",
    iconName: "workspaces",
  },
  {
    label: "Tools",
    href: "/tools",
    description: "Registered local tools catalog, permissions, and safety controls",
    iconName: "tools",
  },
  {
    label: "History",
    href: "/activity",
    description: "Chronological lifecycle events and persisted session history",
    iconName: "history",
  },
];

export const SETTINGS_NAV_ITEM: NavItem = {
  label: "Settings",
  href: "/settings",
  description: "Local AI, backend, SQLite storage, workspace, and tool security",
  iconName: "settings",
};

export const ROUTE_META: Array<{ match: string; label: string; description: string }> = [
  {
    match: "/projects",
    label: "Projects",
    description: "Manage isolated business website projects",
  },
  {
    match: "/website-analyzer",
    label: "Website Analyzer",
    description: "Approval-gated public website fetch and local AI intelligence reports",
  },
  {
    match: "/chat",
    label: "Chat",
    description: "Multi-turn local conversation powered by Ollama",
  },
  {
    match: "/files",
    label: "Documents",
    description: "Scoped read-only local workspace browser and text previews",
  },
  {
    match: "/tasks",
    label: "Workspaces",
    description: "Structured plans, execution progress, results, and logs",
  },
  {
    match: "/approvals",
    label: "Approvals",
    description: "Human-in-the-loop review and version-bound approval controls",
  },
  {
    match: "/tools",
    label: "Tools",
    description: "Registered local tools catalog and execution controls",
  },
  {
    match: "/activity",
    label: "History",
    description: "Chronological lifecycle events and saved conversations",
  },
  {
    match: "/settings",
    label: "Settings",
    description: "Local AI, backend, SQLite storage, workspace, and tool security",
  },
];

export const NAV_ITEMS: NavItem[] = [...PRIMARY_NAV_ITEMS, SETTINGS_NAV_ITEM];
