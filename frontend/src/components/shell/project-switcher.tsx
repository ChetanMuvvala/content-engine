"use client";

import { useTransition } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Check, ChevronDown, FolderKanban, Plus } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { setActiveProject } from "@/lib/actions/projects";
import { cn } from "@/lib/utils";
import type { ShellProject } from "./app-shell";

export function ProjectSwitcher({
  projects,
  activeProjectId,
}: {
  projects: ShellProject[];
  activeProjectId: string | null;
}) {
  const router = useRouter();
  const [pending, startTransition] = useTransition();
  const active = projects.find((project) => project.id === activeProjectId) ?? null;

  function choose(projectId: string) {
    startTransition(async () => {
      const result = await setActiveProject(projectId);
      if (!result.ok) {
        toast.error(result.error);
        return;
      }
      router.refresh();
    });
  }

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button
          variant="outline"
          className="h-9 max-w-[190px] justify-between gap-2 border-white/10 bg-white/[0.03] px-3 font-normal hover:bg-white/[0.06] sm:max-w-[240px]"
          disabled={pending}
        >
          <span className="flex min-w-0 items-center gap-2">
            <FolderKanban className="size-4 shrink-0 text-violet-300" />
            <span className="truncate text-sm text-zinc-200">
              {active?.name ?? "No active project"}
            </span>
          </span>
          <ChevronDown className="size-3.5 shrink-0 text-zinc-500" />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="w-64">
        <DropdownMenuLabel>Active project</DropdownMenuLabel>
        {projects.length === 0 ? (
          <p className="px-2 py-1.5 text-xs text-muted-foreground">
            Create a project to get started.
          </p>
        ) : (
          <DropdownMenuGroup>
            {projects.map((project) => (
              <DropdownMenuItem
                key={project.id}
                disabled={pending}
                onSelect={() => choose(project.id)}
                className="justify-between gap-3"
              >
                <span className="flex min-w-0 items-center gap-2">
                  <span
                    className={cn(
                      "size-1.5 shrink-0 rounded-full",
                      project.status === "active" ? "bg-emerald-400" : "bg-zinc-600",
                    )}
                  />
                  <span className="truncate">{project.name}</span>
                </span>
                {project.id === activeProjectId ? (
                  <Check className="size-3.5 shrink-0 text-violet-300" />
                ) : null}
              </DropdownMenuItem>
            ))}
          </DropdownMenuGroup>
        )}
        <DropdownMenuSeparator />
        <DropdownMenuItem asChild>
          <Link href="/projects">
            <Plus className="size-4" /> Manage projects
          </Link>
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
