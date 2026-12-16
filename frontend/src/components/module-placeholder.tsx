import Link from "next/link";
import { ArrowLeft, CircleCheck, Database, type LucideIcon } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import type { ModuleInfo } from "@/lib/modules";

export function ModulePlaceholder({
  icon: Icon,
  module,
}: {
  icon: LucideIcon;
  module: ModuleInfo;
}) {
  return (
    <div className="space-y-8">
      <div className="flex items-start gap-4">
        <div className="grid size-11 shrink-0 place-items-center rounded-xl border border-violet-400/20 bg-violet-500/10 text-violet-300">
          <Icon className="size-5" />
        </div>
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2.5">
            <h1 className="text-2xl font-semibold tracking-tight text-zinc-50">
              {module.title}
            </h1>
            <Badge
              variant="outline"
              className="border-violet-400/25 bg-violet-500/10 text-violet-200"
            >
              {module.phase}
            </Badge>
          </div>
          <p className="mt-1.5 max-w-2xl text-sm leading-relaxed text-muted-foreground">
            {module.summary}
          </p>
        </div>
      </div>

      <div className="relative overflow-hidden rounded-2xl border border-dashed border-white/[0.1] bg-card/50 px-6 py-12 text-center">
        <div className="pointer-events-none absolute left-1/2 top-0 h-32 w-[360px] -translate-x-1/2 rounded-full bg-violet-600/10 blur-3xl" />
        <div className="relative mx-auto flex max-w-md flex-col items-center gap-4">
          <div className="grid size-12 place-items-center rounded-2xl border border-white/[0.08] bg-white/[0.03] text-zinc-400">
            <Icon className="size-5" />
          </div>
          <div className="space-y-1.5">
            <h2 className="text-sm font-medium text-zinc-200">
              Not built yet — planned for {module.phase}
            </h2>
            <p className="text-sm leading-relaxed text-muted-foreground">
              The route, navigation and database tables exist. The processing workflow for this
              module is built in {module.phase}.
            </p>
          </div>
          <Button asChild variant="outline" size="sm" className="border-white/10 bg-white/[0.03]">
            <Link href="/projects">
              <ArrowLeft className="size-3.5" /> Back to projects
            </Link>
          </Button>
        </div>
      </div>

      <div className="grid gap-4 lg:grid-cols-5">
        <Card className="gap-0 border-0 bg-card py-0 ring-1 ring-white/[0.07] lg:col-span-3">
          <CardHeader className="px-5 pb-3 pt-5">
            <CardTitle className="text-[15px] font-medium text-zinc-100">
              Planned capabilities
            </CardTitle>
            <CardDescription>What this module will do when the phase is complete.</CardDescription>
          </CardHeader>
          <CardContent className="px-5 pb-5">
            <ul className="space-y-2.5">
              {module.capabilities.map((capability) => (
                <li key={capability} className="flex items-start gap-2.5 text-sm text-zinc-300">
                  <CircleCheck className="mt-0.5 size-4 shrink-0 text-violet-300/80" />
                  <span className="leading-relaxed">{capability}</span>
                </li>
              ))}
            </ul>
          </CardContent>
        </Card>

        <Card className="gap-0 border-0 bg-card py-0 ring-1 ring-white/[0.07] lg:col-span-2">
          <CardHeader className="px-5 pb-3 pt-5">
            <CardTitle className="flex items-center gap-2 text-[15px] font-medium text-zinc-100">
              <Database className="size-4 text-violet-300" /> Database ready
            </CardTitle>
            <CardDescription>Tables already created by the Phase 1 migration.</CardDescription>
          </CardHeader>
          <CardContent className="px-5 pb-5">
            <div className="flex flex-wrap gap-1.5">
              {module.tables.map((table) => (
                <code
                  key={table}
                  className="rounded-md border border-white/[0.06] bg-black/30 px-2 py-1 font-mono text-[11px] text-zinc-300"
                >
                  {table}
                </code>
              ))}
            </div>
            <p className="mt-4 text-xs leading-relaxed text-zinc-500">
              The pipeline design and API endpoints are in{" "}
              <code className="text-zinc-400">docs/ARCHITECTURE.md</code>.
            </p>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
