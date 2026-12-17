"use client";

import { useEffect, useState } from "react";
import { CircleAlert, Loader2, Scissors, Volume2 } from "lucide-react";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { applyCleanup, getCleanupPlan } from "@/lib/actions/footage";
import type {
  CleanupAudioSettings,
  CleanupCut,
  CleanupPlan,
} from "@/lib/api/types";
import { cn } from "@/lib/utils";

interface CleanupPanelProps {
  footageId: string;
  onApplied?: () => void;
}

function formatTime(seconds: number): string {
  const safe = Math.max(0, seconds);
  const minutes = Math.floor(safe / 60);
  const rest = safe - minutes * 60;
  return `${minutes}:${rest.toFixed(1).padStart(4, "0")}`;
}

function formatSeconds(seconds: number): string {
  return `${Math.max(0, seconds).toFixed(1)} s`;
}

function cutKindClass(kind: CleanupCut["kind"]): string {
  switch (kind) {
    case "filler":
      return "bg-amber-500/15 text-amber-200";
    case "repeated_start":
      return "bg-violet-500/15 text-violet-200";
    case "silence":
      return "bg-white/[0.06] text-zinc-300";
    default:
      return "bg-sky-500/15 text-sky-200";
  }
}

function AudioToggle({
  checked,
  onChange,
  label,
  hint,
}: {
  checked: boolean;
  onChange: (value: boolean) => void;
  label: string;
  hint: string;
}) {
  return (
    <label className="flex cursor-pointer items-start gap-2.5 rounded-lg border border-white/[0.06] bg-white/[0.02] px-3 py-2 text-xs">
      <input
        type="checkbox"
        checked={checked}
        onChange={(event) => onChange(event.target.checked)}
        className="mt-0.5 size-3.5 shrink-0 accent-sky-400"
      />
      <span>
        <span className="block font-medium text-zinc-200">{label}</span>
        <span className="mt-0.5 block leading-relaxed text-muted-foreground">
          {hint}
        </span>
      </span>
    </label>
  );
}

export function CleanupPanel({ footageId, onApplied }: CleanupPanelProps) {
  const [plan, setPlan] = useState<CleanupPlan | null>(null);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [audio, setAudio] = useState<CleanupAudioSettings | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [applying, setApplying] = useState(false);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      const result = await getCleanupPlan(footageId);
      if (cancelled) return;
      if (result.ok) {
        setPlan(result.data);
        setSelected(new Set(result.data.cuts.map((cut) => cut.id)));
        setAudio(result.data.audio);
      } else {
        setError(result.error);
      }
      setLoading(false);
    })();
    return () => {
      cancelled = true;
    };
  }, [footageId]);

  const cuts = plan?.cuts ?? [];
  const selectedCuts = cuts.filter((cut) => selected.has(cut.id));
  const removed = selectedCuts.reduce(
    (total, cut) => total + (cut.end_seconds - cut.start_seconds),
    0,
  );
  const keep = plan ? Math.max(0, plan.duration_seconds - removed) : 0;
  const audioActive = Boolean(
    audio && (audio.denoise || audio.high_pass || audio.normalize),
  );
  const hasChanges = selectedCuts.length > 0 || audioActive;
  const allSelected = cuts.length > 0 && selectedCuts.length === cuts.length;

  function toggleCut(id: string) {
    setSelected((previous) => {
      const next = new Set(previous);
      if (next.has(id)) {
        next.delete(id);
      } else {
        next.add(id);
      }
      return next;
    });
  }

  function toggleAll() {
    setSelected(
      allSelected ? new Set() : new Set(cuts.map((cut) => cut.id)),
    );
  }

  function patchAudio(patch: Partial<CleanupAudioSettings>) {
    setAudio((previous) => (previous ? { ...previous, ...patch } : previous));
  }

  async function handleApply() {
    if (!plan || !audio || applying || !hasChanges) return;
    setApplying(true);
    const result = await applyCleanup(footageId, {
      cuts: selectedCuts.map((cut) => ({
        start_seconds: cut.start_seconds,
        end_seconds: cut.end_seconds,
      })),
      audio,
    });
    setApplying(false);
    if (!result.ok) {
      toast.error(result.error);
      return;
    }
    toast.success(
      "Cleanup started. The cleaned clip will appear in your footage when it is ready.",
    );
    onApplied?.();
  }

  const applyLabel =
    selectedCuts.length > 0 && audioActive
      ? "Apply cuts and fix audio"
      : selectedCuts.length > 0
        ? "Apply selected cuts"
        : "Fix audio";

  return (
    <section
      className="space-y-3 rounded-xl border border-sky-400/15 bg-sky-500/[0.04] p-4"
      aria-label="Talking-head cleanup"
    >
      <div className="flex items-start gap-2.5">
        <span className="mt-0.5 grid size-7 shrink-0 place-items-center rounded-lg bg-sky-500/15 text-sky-200">
          <Scissors className="size-3.5" />
        </span>
        <div className="min-w-0">
          <h3 className="text-sm font-medium text-zinc-100">
            Talking-head cleanup
          </h3>
          <p className="mt-0.5 text-xs leading-relaxed text-muted-foreground">
            Check the pauses, filler words and repeated starts to cut. Only the
            cuts you keep are applied.
          </p>
        </div>
      </div>

      {loading && (
        <div className="flex items-center gap-2 text-xs text-muted-foreground">
          <Loader2 className="size-3.5 animate-spin" /> Finding cuts and audio
          problems…
        </div>
      )}

      {error && (
        <p className="flex items-start gap-2 rounded-lg border border-red-400/20 bg-red-500/[0.07] px-3 py-2 text-xs leading-relaxed text-red-200">
          <CircleAlert className="mt-0.5 size-3.5 shrink-0" />
          {error}
        </p>
      )}

      {plan && audio && (
        <>
          {plan.notes.map((note) => (
            <p
              key={note}
              className="rounded-lg border border-white/[0.06] bg-white/[0.02] px-3 py-2 text-xs leading-relaxed text-muted-foreground"
            >
              {note}
            </p>
          ))}

          {cuts.length > 0 && (
            <div className="space-y-2">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
                  <Badge
                    variant="secondary"
                    className="bg-white/[0.06] text-zinc-200"
                  >
                    {selectedCuts.length} of {cuts.length} cuts
                  </Badge>
                  <span className="rounded bg-white/[0.04] px-1.5 py-0.5 text-zinc-300">
                    Remove {formatSeconds(removed)}
                  </span>
                  <span className="rounded bg-white/[0.04] px-1.5 py-0.5 text-zinc-400">
                    Keep {formatSeconds(keep)}
                  </span>
                </div>
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  className="h-7 px-2 text-xs text-zinc-300"
                  onClick={toggleAll}
                >
                  {allSelected ? "Clear all" : "Select all"}
                </Button>
              </div>

              <ul className="max-h-56 space-y-1.5 overflow-y-auto pr-1">
                {cuts.map((cut) => {
                  const checked = selected.has(cut.id);
                  return (
                    <li key={cut.id}>
                      <label
                        className={cn(
                          "flex cursor-pointer items-start gap-2.5 rounded-lg border px-3 py-2 text-xs transition-colors",
                          checked
                            ? "border-white/[0.1] bg-white/[0.04]"
                            : "border-white/[0.04] bg-transparent opacity-55",
                        )}
                      >
                        <input
                          type="checkbox"
                          checked={checked}
                          onChange={() => toggleCut(cut.id)}
                          className="mt-0.5 size-3.5 shrink-0 accent-sky-400"
                        />
                        <span className="min-w-0 flex-1">
                          <span className="flex flex-wrap items-center gap-1.5">
                            <span
                              className={cn(
                                "rounded px-1.5 py-0.5 text-[10px] font-medium uppercase tracking-wide",
                                cutKindClass(cut.kind),
                              )}
                            >
                              {cut.label}
                            </span>
                            <span className="font-mono text-[11px] text-zinc-300">
                              {formatTime(cut.start_seconds)} –{" "}
                              {formatTime(cut.end_seconds)}
                            </span>
                          </span>
                          <span className="mt-1 block leading-relaxed text-muted-foreground">
                            {cut.detail}
                          </span>
                          {cut.text && (
                            <span className="mt-0.5 block truncate italic text-zinc-300">
                              “{cut.text}”
                            </span>
                          )}
                        </span>
                      </label>
                    </li>
                  );
                })}
              </ul>
            </div>
          )}

          <div className="space-y-2">
            <div className="flex items-center gap-1.5 text-xs font-medium text-zinc-200">
              <Volume2 className="size-3.5 text-sky-200" /> Audio fix
            </div>
            <div className="grid gap-1.5 sm:grid-cols-3">
              <AudioToggle
                checked={audio.denoise}
                onChange={(value) => patchAudio({ denoise: value })}
                label="Reduce noise"
                hint={`Removes background hiss (${audio.noise_reduction_db} dB).`}
              />
              <AudioToggle
                checked={audio.high_pass}
                onChange={(value) => patchAudio({ high_pass: value })}
                label="Remove low rumble"
                hint={`High-pass filter at ${audio.high_pass_hz} Hz.`}
              />
              <AudioToggle
                checked={audio.normalize}
                onChange={(value) => patchAudio({ normalize: value })}
                label="Normalize loudness"
                hint={`Targets ${audio.target_lufs} LUFS.`}
              />
            </div>
          </div>

          <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
            <p className="text-[11px] leading-relaxed text-muted-foreground">
              This makes a new cleaned clip. Your original stays unchanged.
            </p>
            <Button
              type="button"
              size="sm"
              className="h-8 shrink-0 gap-1.5"
              disabled={applying || !hasChanges}
              onClick={() => void handleApply()}
            >
              {applying ? (
                <Loader2 className="size-3.5 animate-spin" />
              ) : (
                <Scissors className="size-3.5" />
              )}
              {applyLabel}
            </Button>
          </div>
        </>
      )}
    </section>
  );
}
