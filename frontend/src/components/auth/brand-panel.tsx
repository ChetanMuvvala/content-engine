import { Film, Layers, WandSparkles } from "lucide-react";
import { Logo } from "@/components/brand/logo";

const FEATURES = [
  {
    icon: Film,
    title: "Footage library",
    text: "Upload, sync from Google Drive, transcribe and search with natural language.",
  },
  {
    icon: WandSparkles,
    title: "Automatic recreation",
    text: "Analyze reference edits and rebuild them with your own footage.",
  },
  {
    icon: Layers,
    title: "Branded rendering",
    text: "Apply your Brand Kit automatically and render finished videos in-app.",
  },
];

export function BrandPanel() {
  return (
    <aside className="relative hidden w-[46%] shrink-0 flex-col justify-between overflow-hidden border-r border-white/[0.06] bg-[#0b0b0e] p-10 lg:flex xl:p-14">
      <div className="ce-grid pointer-events-none absolute inset-0 opacity-70" />
      <div className="pointer-events-none absolute -left-24 top-1/4 h-[440px] w-[440px] rounded-full bg-violet-600/20 blur-[120px]" />
      <div className="pointer-events-none absolute -bottom-32 right-0 h-[320px] w-[320px] rounded-full bg-fuchsia-600/10 blur-[110px]" />

      <div className="relative">
        <Logo href="/login" />
      </div>

      <div className="relative max-w-md space-y-8">
        <div className="space-y-4">
          <span className="inline-flex items-center gap-2 rounded-full border border-violet-400/20 bg-violet-500/10 px-3 py-1 text-[11px] font-medium uppercase tracking-[0.14em] text-violet-200">
            <span className="size-1.5 rounded-full bg-violet-300" />
            AI content production
          </span>
          <h1 className="text-3xl font-semibold leading-[1.15] tracking-tight text-zinc-50 xl:text-4xl">
            Turn raw footage into a content engine.
          </h1>
          <p className="text-sm leading-relaxed text-zinc-400">
            One workflow for footage, research, reference analysis, automatic recreation and branded
            renders.
          </p>
        </div>

        <ul className="space-y-4">
          {FEATURES.map((feature) => {
            const Icon = feature.icon;
            return (
              <li key={feature.title} className="flex gap-3">
                <span className="mt-0.5 grid size-8 shrink-0 place-items-center rounded-lg border border-white/[0.07] bg-white/[0.03] text-violet-300">
                  <Icon className="size-4" />
                </span>
                <div>
                  <p className="text-sm font-medium text-zinc-200">{feature.title}</p>
                  <p className="mt-0.5 text-sm leading-relaxed text-zinc-500">{feature.text}</p>
                </div>
              </li>
            );
          })}
        </ul>
      </div>

      <div className="relative flex items-center gap-3 text-xs text-zinc-500">
        <span className="font-medium uppercase tracking-[0.16em]">Phase 1</span>
        <span className="h-px w-6 bg-white/10" />
        <span>Foundation</span>
      </div>
    </aside>
  );
}
