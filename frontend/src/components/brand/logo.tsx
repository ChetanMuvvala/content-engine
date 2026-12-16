import Link from "next/link";
import { Clapperboard } from "lucide-react";
import { cn } from "@/lib/utils";

export function LogoMark({ className }: { className?: string }) {
  return (
    <span
      className={cn(
        "relative grid size-8 shrink-0 place-items-center rounded-[10px] bg-gradient-to-br from-violet-500 via-violet-600 to-fuchsia-600 text-white shadow-lg shadow-violet-950/50 ring-1 ring-white/15",
        className,
      )}
    >
      <Clapperboard className="size-4" strokeWidth={2.2} />
    </span>
  );
}

export function Logo({
  compact = false,
  className,
  href = "/projects",
}: {
  compact?: boolean;
  className?: string;
  href?: string;
}) {
  return (
    <Link
      href={href}
      aria-label="Content Engine home"
      className={cn("flex min-w-0 items-center gap-2.5", className)}
    >
      <LogoMark />
      {!compact && (
        <span className="flex min-w-0 flex-col leading-none">
          <span className="truncate text-sm font-semibold tracking-tight text-zinc-50">
            Content Engine
          </span>
          <span className="mt-1 text-[10px] font-medium uppercase tracking-[0.16em] text-zinc-500">
            AI Production
          </span>
        </span>
      )}
    </Link>
  );
}
