"use client";

import { useSyncExternalStore, useState, type ReactNode } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  BarChart3,
  Bookmark,
  ChevronRight,
  Clapperboard,
  Film,
  FolderKanban,
  LayoutGrid,
  Menu,
  Palette,
  PanelLeftClose,
  PanelLeftOpen,
  Radar,
  Scissors,
  X,
  type LucideIcon,
} from "lucide-react";
import { Logo } from "@/components/brand/logo";
import { ProjectSwitcher } from "@/components/shell/project-switcher";
import { UserMenu } from "@/components/shell/user-menu";
import { Button } from "@/components/ui/button";
import type { ProjectStatus } from "@/lib/api/types";
import { SIDEBAR_STORAGE_KEY } from "@/lib/constants";
import { cn } from "@/lib/utils";

export interface ShellProject {
  id: string;
  name: string;
  status: ProjectStatus;
}

export type ApiStatus = "online" | "degraded" | "offline";

interface NavItem {
  title: string;
  href: string;
  icon: LucideIcon;
}

interface NavSection {
  label: string;
  items: NavItem[];
}

const NAV_SECTIONS: NavSection[] = [
  {
    label: "Projects",
    items: [{ title: "Projects", href: "/projects", icon: FolderKanban }],
  },
  {
    label: "Pre-production",
    items: [
      { title: "Footage", href: "/footage", icon: Film },
      { title: "Repurpose", href: "/clips", icon: Scissors },
      { title: "References", href: "/references", icon: Clapperboard },
      { title: "Research", href: "/research", icon: Radar },
      { title: "Saved", href: "/saved", icon: Bookmark },
    ],
  },
  {
    label: "Production",
    items: [{ title: "Content", href: "/content", icon: LayoutGrid }],
  },
  {
    label: "Post-production",
    items: [{ title: "Insights", href: "/insights", icon: BarChart3 }],
  },
  {
    label: "Settings",
    items: [{ title: "Brand Kit", href: "/brand-kit", icon: Palette }],
  },
];

const ALL_ITEMS = NAV_SECTIONS.flatMap((section) => section.items);

const API_STATUS: Record<
  ApiStatus,
  { label: string; className: string; dot: string; title: string }
> = {
  online: {
    label: "API online",
    className: "border-emerald-400/20 bg-emerald-400/10 text-emerald-300",
    dot: "bg-emerald-400",
    title: "The frontend can reach the backend API and database.",
  },
  degraded: {
    label: "API degraded",
    className: "border-amber-400/20 bg-amber-400/10 text-amber-300",
    dot: "bg-amber-400",
    title: "The API is reachable, but the database or auth config is incomplete.",
  },
  offline: {
    label: "API offline",
    className: "border-red-400/20 bg-red-400/10 text-red-300",
    dot: "bg-red-400",
    title: "The frontend cannot reach the backend API. Check BACKEND_URL.",
  },
};

function pageTitleFor(pathname: string): string {
  const match = [...ALL_ITEMS]
    .sort((a, b) => b.href.length - a.href.length)
    .find((item) => pathname === item.href || pathname.startsWith(`${item.href}/`));
  return match?.title ?? "Projects";
}

function SidebarContent({
  collapsed,
  activeProject,
  onNavigate,
}: {
  collapsed: boolean;
  activeProject: ShellProject | null;
  onNavigate?: () => void;
}) {
  const pathname = usePathname();

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div
        className={cn(
          "flex h-16 shrink-0 items-center",
          collapsed ? "justify-center px-3" : "px-4",
        )}
      >
        <Logo compact={collapsed} />
      </div>

      <nav className="ce-scrollbar flex-1 overflow-y-auto px-3 pb-4">
        {NAV_SECTIONS.map((section, index) => (
          <div
            key={section.label}
            className={cn(
              index > 0 &&
                (collapsed
                  ? "mt-3 border-t border-white/[0.06] pt-3"
                  : "mt-5"),
            )}
          >
            {!collapsed && (
              <p className="mb-1.5 px-2 text-[10px] font-semibold uppercase tracking-[0.18em] text-zinc-500">
                {section.label}
              </p>
            )}
            <ul className="space-y-0.5">
              {section.items.map((item) => {
                const Icon = item.icon;
                const active =
                  pathname === item.href || pathname.startsWith(`${item.href}/`);
                return (
                  <li key={item.href}>
                    <Link
                      href={item.href}
                      onClick={onNavigate}
                      aria-current={active ? "page" : undefined}
                      title={collapsed ? item.title : undefined}
                      className={cn(
                        "group relative flex h-9 items-center gap-2.5 rounded-lg px-2.5 text-sm transition-colors",
                        active
                          ? "bg-white/[0.07] font-medium text-zinc-50"
                          : "text-zinc-400 hover:bg-white/[0.04] hover:text-zinc-100",
                        collapsed && "justify-center px-0",
                      )}
                    >
                      {active && !collapsed && (
                        <span className="absolute left-0 top-1/2 h-4 w-0.5 -translate-y-1/2 rounded-full bg-violet-400" />
                      )}
                      <Icon
                        className={cn(
                          "size-4 shrink-0",
                          active
                            ? "text-violet-300"
                            : "text-zinc-500 group-hover:text-zinc-300",
                        )}
                      />
                      {!collapsed && <span className="truncate">{item.title}</span>}
                    </Link>
                  </li>
                );
              })}
            </ul>
          </div>
        ))}
      </nav>

      {!collapsed && (
        <div className="shrink-0 px-3 pb-3">
          <div className="rounded-xl border border-white/[0.06] bg-white/[0.02] p-3">
            <p className="text-[10px] font-semibold uppercase tracking-[0.16em] text-zinc-500">
              Active project
            </p>
            <p className="mt-1.5 truncate text-sm font-medium text-zinc-200">
              {activeProject?.name ?? "No active project"}
            </p>
            <p className="mt-0.5 text-xs text-zinc-500">
              {activeProject
                ? activeProject.status === "active"
                  ? "Workspace ready"
                  : "Archived project"
                : "Create one in Projects"}
            </p>
          </div>
        </div>
      )}
    </div>
  );
}

const SIDEBAR_TOGGLE_EVENT = "ce-sidebar-toggle";

function subscribeSidebar(onStoreChange: () => void): () => void {
  window.addEventListener("storage", onStoreChange);
  window.addEventListener(SIDEBAR_TOGGLE_EVENT, onStoreChange);
  return () => {
    window.removeEventListener("storage", onStoreChange);
    window.removeEventListener(SIDEBAR_TOGGLE_EVENT, onStoreChange);
  };
}

function getSidebarSnapshot(): boolean {
  try {
    return window.localStorage.getItem(SIDEBAR_STORAGE_KEY) === "1";
  } catch {
    return false;
  }
}

function getServerSidebarSnapshot(): boolean {
  return false;
}

export interface AppShellProps {
  user: { email: string | null };
  projects: ShellProject[];
  activeProjectId: string | null;
  apiStatus: ApiStatus;
  children: ReactNode;
}

export function AppShell({
  user,
  projects,
  activeProjectId,
  apiStatus,
  children,
}: AppShellProps) {
  const pathname = usePathname();
  const collapsed = useSyncExternalStore(
    subscribeSidebar,
    getSidebarSnapshot,
    getServerSidebarSnapshot,
  );
  const [mobileOpen, setMobileOpen] = useState(false);

  function toggleCollapsed() {
    try {
      window.localStorage.setItem(SIDEBAR_STORAGE_KEY, collapsed ? "0" : "1");
    } catch {
      // Ignore storage errors.
    }
    window.dispatchEvent(new Event(SIDEBAR_TOGGLE_EVENT));
  }

  const activeProject =
    projects.find((project) => project.id === activeProjectId) ?? null;
  const pageTitle = pageTitleFor(pathname);
  const api = API_STATUS[apiStatus];

  return (
    <div className="flex min-h-svh w-full bg-background">
      <aside
        className={cn(
          "sticky top-0 hidden h-svh shrink-0 flex-col border-r border-sidebar-border bg-sidebar transition-[width] duration-200 md:flex",
          collapsed ? "w-[72px]" : "w-[260px]",
        )}
      >
        <div className="min-h-0 flex-1">
          <SidebarContent collapsed={collapsed} activeProject={activeProject} />
        </div>
        <div
          className={cn(
            "shrink-0 border-t border-white/[0.06] p-3",
            collapsed && "flex justify-center",
          )}
        >
          <button
            type="button"
            onClick={toggleCollapsed}
            aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
            title={collapsed ? "Expand sidebar" : "Collapse sidebar"}
            className={cn(
              "flex h-9 items-center gap-2.5 rounded-lg px-2.5 text-sm text-zinc-400 transition-colors hover:bg-white/[0.04] hover:text-zinc-100",
              collapsed ? "w-9 justify-center px-0" : "w-full",
            )}
          >
            {collapsed ? (
              <PanelLeftOpen className="size-4" />
            ) : (
              <>
                <PanelLeftClose className="size-4" />
                <span>Collapse sidebar</span>
              </>
            )}
          </button>
        </div>
      </aside>

      {mobileOpen && (
        <div
          className="fixed inset-0 z-50 md:hidden"
          role="dialog"
          aria-modal="true"
          aria-label="Navigation"
        >
          <button
            type="button"
            aria-label="Close navigation"
            className="absolute inset-0 bg-black/70 backdrop-blur-sm"
            onClick={() => setMobileOpen(false)}
          />
          <aside className="absolute inset-y-0 left-0 flex w-[282px] flex-col border-r border-sidebar-border bg-sidebar shadow-2xl">
            <button
              type="button"
              onClick={() => setMobileOpen(false)}
              aria-label="Close navigation"
              className="absolute right-3 top-4 z-10 grid size-8 place-items-center rounded-lg text-zinc-400 hover:bg-white/[0.06] hover:text-zinc-100"
            >
              <X className="size-4" />
            </button>
            <div className="min-h-0 flex-1">
              <SidebarContent
                collapsed={false}
                activeProject={activeProject}
                onNavigate={() => setMobileOpen(false)}
              />
            </div>
          </aside>
        </div>
      )}

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex h-16 shrink-0 items-center gap-3 border-b border-white/[0.06] bg-background/80 px-4 backdrop-blur-xl sm:px-6">
          <Button
            variant="ghost"
            size="icon"
            className="md:hidden"
            onClick={() => setMobileOpen(true)}
            aria-label="Open navigation"
          >
            <Menu className="size-5" />
          </Button>

          <ProjectSwitcher projects={projects} activeProjectId={activeProjectId} />

          <div className="hidden min-w-0 items-center gap-1.5 text-sm text-zinc-500 md:flex">
            <ChevronRight className="size-3.5 shrink-0" />
            <span className="truncate text-zinc-300">{pageTitle}</span>
          </div>

          <div className="ml-auto flex items-center gap-2 sm:gap-3">
            <div
              className={cn(
                "hidden items-center gap-1.5 rounded-full border px-2.5 py-1 text-[11px] font-medium sm:flex",
                api.className,
              )}
              title={api.title}
            >
              <span className={cn("size-1.5 rounded-full", api.dot)} />
              {api.label}
            </div>
            <UserMenu email={user.email} />
          </div>
        </header>

        <main className="flex-1 px-4 py-6 sm:px-6 lg:px-8 lg:py-8">
          <div className="mx-auto w-full max-w-6xl">{children}</div>
        </main>
      </div>
    </div>
  );
}
