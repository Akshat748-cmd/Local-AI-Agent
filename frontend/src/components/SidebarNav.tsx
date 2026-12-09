"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  FileText,
  FolderKanban,
  Globe,
  History,
  Layers,
  MessageSquare,
  Settings,
  Wrench,
} from "lucide-react";
import { PRIMARY_NAV_ITEMS, type NavItem } from "@/lib/navigation";

export function NavIcon({ name }: { name: NavItem["iconName"] }) {
  const iconClass = "h-4 w-4 shrink-0";
  switch (name) {
    case "projects":
      return <FolderKanban className={iconClass} />;
    case "chat":
      return <MessageSquare className={iconClass} />;
    case "website":
      return <Globe className={iconClass} />;
    case "documents":
      return <FileText className={iconClass} />;
    case "workspaces":
      return <Layers className={iconClass} />;
    case "tools":
      return <Wrench className={iconClass} />;
    case "history":
      return <History className={iconClass} />;
    case "settings":
      return <Settings className={iconClass} />;
  }
}

interface SidebarNavProps {
  items?: NavItem[];
  onNavigate?: () => void;
}

export function SidebarNav({
  items = PRIMARY_NAV_ITEMS,
  onNavigate,
}: SidebarNavProps) {
  const pathname = usePathname();

  return (
    <nav aria-label="Dashboard navigation" className="flex flex-col gap-0.5">
      {items.map((item) => {
        const isActive =
          item.href === "/chat"
            ? pathname === "/" || pathname.startsWith("/chat")
            : item.href === "/tasks"
              ? pathname.startsWith("/tasks") || pathname.startsWith("/approvals")
              : pathname.startsWith(item.href);

        return (
          <Link
            key={item.href}
            href={item.href}
            onClick={onNavigate}
            className={`group flex items-center gap-2.5 rounded-[9px] border px-2.5 py-1.5 text-[12.5px] font-medium transition-colors ${
              isActive
                ? "border-[var(--border-subtle)] bg-[var(--bg-surface-elevated)] text-[var(--text-primary)] shadow-[0_1px_2px_rgba(0,0,0,0.12)]"
                : "border-transparent text-[var(--text-secondary)] hover:bg-[var(--bg-surface-hover)] hover:text-[var(--text-primary)]"
            }`}
          >
            <span
              className={
                isActive
                  ? "text-[var(--accent-bright)]"
                  : "text-[var(--text-muted)] group-hover:text-[var(--text-primary)]"
              }
            >
              <NavIcon name={item.iconName} />
            </span>
            <span className="flex-1 truncate">{item.label}</span>
          </Link>
        );
      })}
    </nav>
  );
}
