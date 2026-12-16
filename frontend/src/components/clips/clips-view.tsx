"use client";

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { toast } from "sonner";
import {
  CheckCircle2,
  CircleAlert,
  Clock,
  Film,
  Loader2,
  Play,
  RefreshCw,
  Scissors,
  Sparkles,
  XCircle,
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import {
  approveSuggestedClip,
  rejectSuggestedClip,
  retryClipJob,
  suggestClips,
} from "@/lib/actions/clips";
import type {
  ClipContentType,
  FeaturesHealth,
  FootageAsset,
  JobBrief,
  SuggestedClip,
} from "@/lib/api/types";
import { cn } from "@/lib/utils";

const CONTENT_TYPE_LABELS: Record<ClipContentType, string> = {
  hook: "Hook",
  educational: "Educational",
  story: "Story",
  reaction: "Reaction",
  cta: "Call to action",
  insight: "Insight",
  other: "Other",
};

const CONTENT_TYPE_STYLES: Record<ClipContentType, string> = {
  hook: "border-amber-400/25 bg-amber-500/15 text-amber-200",
  educational: "border-sky-400/25 bg-sky-500/15 text-sky-200",
  story: "border-violet-400/25 bg-violet-500/15 text-violet-200",
  reaction: "border-rose-400/25 bg-rose-500/15 text-rose-200",
  cta: "border-emerald-400/25 bg-emerald-500/15 text-emerald-200",
  insight: "border-indigo-400/25 bg-indigo-500/15 text-indigo-200",
  other: "border-white/10 bg-white/[0.04] text-zinc-300",
};

function formatDuration(seconds: number | null): string {
  if (seconds === null || !Number.isFinite(seconds)) return "—";
  const total = Math.max(0, Math.round(seconds));
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const rest = total % 60;
  if (hours > 0) {
    return `${hours}:${String(minutes).padStart(2, "0")}:${String(rest).padStart(2, "0")}`;
  }
  return `${minutes}:${String(rest).padStart(2, "0")}`;
}

function isJobActive(job: JobBrief | null | undefined): boolean {
  return job !== null && job !== undefined && (job.status === "queued" || job.status === "running");
}

function assetName(asset: FootageAsset): string {
  return asset.title || asset.filename;
}

type TranscriptState = "ready" | "transcribing" | "missing";

function transcriptState(source: FootageAsset): TranscriptState {
  if (source.transcript_text && source.transcript_text.trim().length > 0) {
    return "ready";
  }
  if (
    source.job &&
    (source.job.kind === "ingest_footage" || source.job.kind === "transcribe_footage") &&
    isJobActive(source.job)
  ) {
    return "transcribing";
  }
  return "missing";
}

function suggestionStatusRank(clip: SuggestedClip): number {
  return clip.status === "rejected" ? 1 : 0;
}

interface SourceCardProps {
  source: FootageAsset;
  selected: boolean;
  suggestionCount: number;
  busy: boolean;
  onSelect: () => void;
  onSuggest: () => void;
}

function SourceCard({
  source,
  selected,
  suggestionCount,
  busy,
  onSelect,
  onSuggest,
}: SourceCardProps) {
  const transcript = transcriptState(source);
  const suggestJob =
    source.job && source.job.kind === "suggest_clips" ? source.job : null;
  const active = isJobActive(suggestJob);
  const failed = suggestJob?.status === "failed";

  return (
    <Card
      className={cn(
        "gap-0 border p-3 transition-colors",
        selected
          ? "border-violet-400/30 bg-violet-500/[0.06]"
          : "border-white/[0.07] bg-card/60 hover:border-white/[0.14]",
      )}
    >
      <button
        type="button"
        onClick={onSelect}
        className="flex w-full cursor-pointer items-start gap-3 text-left"
        aria-pressed={selected}
      >
        <span className="relative block h-12 w-20 shrink-0 overflow-hidden rounded-md bg-black/40">
          {source.thumbnail_storage_key ? (
            // eslint-disable-next-line @next/next/no-img-element -- authenticated thumbnail route
            <img
              src={`/api/footage/${source.id}/thumbnail`}
              alt=""
              className="h-full w-full object-cover"
              loading="lazy"
            />
          ) : (
            <span className="flex h-full w-full items-center justify-center">
              <Film className="size-4 text-zinc-700" />
            </span>
          )}
        </span>
        <span className="min-w-0 flex-1">
          <span className="block truncate text-sm font-medium text-zinc-100">
            {assetName(source)}
          </span>
          <span className="mt-0.5 block truncate text-[11px] text-muted-foreground">
            {formatDuration(source.duration_seconds)} · {source.orientation}
          </span>
          <span className="mt-1.5 flex items-center gap-1.5 text-[11px]">
            {transcript === "ready" ? (
              <span className="text-emerald-300/90">Transcript ready</span>
            ) : transcript === "transcribing" ? (
              <span className="inline-flex items-center gap-1 text-sky-300">
                <Loader2 className="size-3 animate-spin" /> Transcribing…
              </span>
            ) : (
              <span className="text-zinc-500">No transcript yet</span>
            )}
            {suggestionCount > 0 && (
              <span className="text-violet-300/90">
                · {suggestionCount} {suggestionCount === 1 ? "idea" : "ideas"}
              </span>
            )}
          </span>
        </span>
      </button>
      <div className="mt-2.5 flex items-center justify-between gap-2">
        <span className="min-w-0 truncate text-[11px] text-zinc-500">
          {failed
            ? "Last run failed"
            : active
              ? `Finding clips ${suggestJob?.progress ?? 0}%`
              : suggestionCount > 0
                ? "Suggestions ready"
                : "Select this video"}
        </span>
        <Button
          size="sm"
          variant="secondary"
          className="h-7 shrink-0 gap-1.5"
          disabled={transcript !== "ready" || active || busy}
          onClick={onSuggest}
        >
          {active ? (
            <Loader2 className="size-3.5 animate-spin" />
          ) : (
            <Sparkles className="size-3.5" />
          )}
          {active ? "Finding…" : suggestionCount > 0 ? "Find again" : "Find clips"}
        </Button>
      </div>
    </Card>
  );
}

interface SuggestionCardProps {
  clip: SuggestedClip;
  savedAsset: FootageAsset | null;
  busy: boolean;
  onApprove: () => void;
  onReject: () => void;
  onRetry: (job: JobBrief) => void;
  onPreview: (asset: FootageAsset) => void;
}

function SuggestionCard({
  clip,
  savedAsset,
  busy,
  onApprove,
  onReject,
  onRetry,
  onPreview,
}: SuggestionCardProps) {
  const extractJob =
    clip.job && clip.job.kind === "extract_clip" ? clip.job : null;
  const extracting = isJobActive(extractJob);
  const extractFailed = extractJob?.status === "failed";
  const duration = clip.end_seconds - clip.start_seconds;
  const rejected = clip.status === "rejected";
  const savedProgress =
    savedAsset?.job?.progress ??
    (savedAsset?.status === "pending" ? 5 : savedAsset?.status === "processing" ? 40 : 0);
  const savedReady = savedAsset?.status === "ready";
  const savedFailed = savedAsset?.status === "failed";

  return (
    <Card
      className={cn(
        "gap-0 border p-4",
        rejected
          ? "border-white/[0.05] bg-card/30 opacity-70"
          : "border-white/[0.07] bg-card/60",
      )}
    >
      <div className="flex flex-wrap items-center gap-1.5">
        <Badge className={cn("border", CONTENT_TYPE_STYLES[clip.content_type])}>
          {CONTENT_TYPE_LABELS[clip.content_type]}
        </Badge>
        <span className="inline-flex items-center gap-1 rounded bg-white/[0.04] px-1.5 py-0.5 text-[11px] text-zinc-300">
          <Clock className="size-3" />
          {formatDuration(clip.start_seconds)} – {formatDuration(clip.end_seconds)}
        </span>
        <span className="rounded bg-white/[0.04] px-1.5 py-0.5 text-[11px] text-zinc-400">
          {formatDuration(duration)} long
        </span>
        {clip.score !== null && (
          <span className="ml-auto text-[11px] text-violet-300/90">
            Score {Math.round(clip.score * 100)}%
          </span>
        )}
      </div>

      <h3 className="mt-2.5 text-sm font-medium text-zinc-100">{clip.title}</h3>
      {clip.description && (
        <p className="mt-1 text-xs leading-relaxed text-zinc-300">{clip.description}</p>
      )}
      {clip.rationale && (
        <p className="mt-1.5 flex items-start gap-1.5 text-xs leading-relaxed text-muted-foreground">
          <Sparkles className="mt-0.5 size-3.5 shrink-0 text-violet-300/80" />
          <span>{clip.rationale}</span>
        </p>
      )}
      {clip.transcript_excerpt && (
        <p className="mt-3 rounded-lg border border-white/[0.06] bg-white/[0.02] px-3 py-2 text-xs italic leading-relaxed text-zinc-400">
          “{clip.transcript_excerpt}”
        </p>
      )}

      {extracting && (
        <div className="mt-3 space-y-1.5">
          <div className="flex items-center justify-between text-xs text-sky-300">
            <span className="inline-flex items-center gap-1.5">
              <Loader2 className="size-3.5 animate-spin" /> Extracting clip…
            </span>
            <span>{extractJob?.progress ?? 0}%</span>
          </div>
          <div className="h-1.5 overflow-hidden rounded bg-white/[0.06]">
            <div
              className="h-full bg-sky-400 transition-all"
              style={{ width: `${extractJob?.progress ?? 0}%` }}
            />
          </div>
        </div>
      )}

      {!extracting && extractFailed && !clip.footage_id && (
        <div className="mt-3 space-y-2 rounded-lg border border-red-400/20 bg-red-500/[0.07] px-3 py-2">
          <p className="flex items-start gap-2 text-xs leading-relaxed text-red-200">
            <CircleAlert className="mt-0.5 size-3.5 shrink-0" />
            <span>{extractJob?.error || "Clip extraction failed."}</span>
          </p>
          <div className="flex flex-wrap gap-2">
            <Button
              size="sm"
              variant="outline"
              className="h-7 gap-1.5 border-white/10 bg-white/[0.03]"
              disabled={busy || !extractJob}
              onClick={() => extractJob && onRetry(extractJob)}
            >
              <RefreshCw className={cn("size-3.5", busy && "animate-spin")} /> Retry
            </Button>
          </div>
        </div>
      )}

      {!extracting && clip.footage_id && (
        <div className="mt-3 space-y-2">
          {savedReady && savedAsset ? (
            <div className="flex flex-wrap items-center gap-2 rounded-lg border border-emerald-400/20 bg-emerald-500/[0.07] px-3 py-2">
              <span className="inline-flex items-center gap-1.5 text-xs font-medium text-emerald-200">
                <CheckCircle2 className="size-3.5" /> Saved to Footage
              </span>
              {savedAsset.proxy_storage_key && (
                <Button
                  size="sm"
                  variant="secondary"
                  className="ml-auto h-7 gap-1.5"
                  onClick={() => onPreview(savedAsset)}
                >
                  <Play className="size-3.5" /> Preview
                </Button>
              )}
              <Button
                asChild
                size="sm"
                variant="outline"
                className={cn(
                  "h-7 gap-1.5 border-white/10 bg-white/[0.03]",
                  !savedAsset.proxy_storage_key && "ml-auto",
                )}
              >
                <Link href="/footage">Open Footage</Link>
              </Button>
            </div>
          ) : savedFailed && savedAsset ? (
            <div className="rounded-lg border border-red-400/20 bg-red-500/[0.07] px-3 py-2 text-xs leading-relaxed text-red-200">
              The clip was saved, but processing failed:{" "}
              {savedAsset.processing_error || "Open Footage to reprocess it."}
            </div>
          ) : (
            <div className="rounded-lg border border-sky-400/20 bg-sky-500/[0.06] px-3 py-2">
              <div className="flex items-center justify-between text-xs text-sky-200">
                <span className="inline-flex items-center gap-1.5">
                  <Loader2 className="size-3.5 animate-spin" /> Preparing saved clip…
                </span>
                {savedAsset && <span>{savedProgress}%</span>}
              </div>
              {savedAsset && (
                <div className="mt-1.5 h-1.5 overflow-hidden rounded bg-white/[0.06]">
                  <div
                    className="h-full bg-sky-400 transition-all"
                    style={{ width: `${savedProgress}%` }}
                  />
                </div>
              )}
            </div>
          )}
        </div>
      )}

      {!extracting &&
        !clip.footage_id &&
        !(extractFailed && clip.status === "approved") && (
          <div className="mt-3.5 flex flex-wrap items-center gap-2 border-t border-white/[0.05] pt-3">
            {rejected && <span className="text-xs text-zinc-500">Rejected</span>}
            <Button
              size="sm"
              className="h-8 gap-1.5 bg-zinc-50 text-zinc-950 hover:bg-zinc-200"
              disabled={busy}
              onClick={onApprove}
            >
              {busy ? (
                <Loader2 className="size-3.5 animate-spin" />
              ) : (
                <Scissors className="size-3.5" />
              )}
              {rejected ? "Save anyway" : "Save clip"}
            </Button>
            {!rejected && (
              <Button
                size="sm"
                variant="outline"
                className="h-8 gap-1.5 border-white/10 bg-white/[0.03] text-zinc-300"
                disabled={busy}
                onClick={onReject}
              >
                <XCircle className="size-3.5" /> Reject
              </Button>
            )}
          </div>
        )}

      {!extracting &&
        !clip.footage_id &&
        extractFailed &&
        clip.status === "approved" && (
          <div className="mt-3.5 flex flex-wrap items-center gap-2 border-t border-white/[0.05] pt-3">
            <Button
              size="sm"
              variant="outline"
              className="h-8 gap-1.5 border-white/10 bg-white/[0.03]"
              disabled={busy}
              onClick={onReject}
            >
              <XCircle className="size-3.5" /> Dismiss
            </Button>
          </div>
        )}
    </Card>
  );
}

interface ClipsViewProps {
  projectName: string;
  assets: FootageAsset[];
  clips: SuggestedClip[];
  features: FeaturesHealth | null;
  initialError: string | null;
}

export function ClipsView({
  projectName,
  assets,
  clips,
  features,
  initialError,
}: ClipsViewProps) {
  const router = useRouter();
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [busyKey, setBusyKey] = useState<string | null>(null);
  const [showRejected, setShowRejected] = useState(false);
  const [previewAsset, setPreviewAsset] = useState<FootageAsset | null>(null);

  const sources = useMemo(
    () => assets.filter((asset) => asset.source_type !== "clip" && asset.status === "ready"),
    [assets],
  );
  const suggestionsBySource = useMemo(() => {
    const map = new Map<string, SuggestedClip[]>();
    for (const clip of clips) {
      const list = map.get(clip.source_footage_id) ?? [];
      list.push(clip);
      map.set(clip.source_footage_id, list);
    }
    for (const list of map.values()) {
      list.sort(
        (a, b) =>
          suggestionStatusRank(a) - suggestionStatusRank(b) ||
          a.start_seconds - b.start_seconds,
      );
    }
    return map;
  }, [clips]);

  const fallbackSource = useMemo(() => {
    const withClips = new Set(clips.map((clip) => clip.source_footage_id));
    return sources.find((source) => withClips.has(source.id)) ?? sources[0] ?? null;
  }, [clips, sources]);
  const selectedSource = sources.find((source) => source.id === selectedId) ?? fallbackSource;

  const activeWork =
    assets.some(
      (asset) =>
        asset.status === "pending" ||
        asset.status === "processing" ||
        isJobActive(asset.job),
    ) || clips.some((clip) => isJobActive(clip.job));

  useEffect(() => {
    if (!activeWork) return;
    const interval = setInterval(() => router.refresh(), 3000);
    return () => clearInterval(interval);
  }, [activeWork, router]);

  async function handleSuggest(source: FootageAsset) {
    const key = `suggest:${source.id}`;
    setBusyKey(key);
    const result = await suggestClips(source.id);
    setBusyKey(null);
    if (!result.ok) {
      toast.error(result.error);
      return;
    }
    toast.success("Finding clip suggestions…");
    router.refresh();
  }

  async function handleApprove(clip: SuggestedClip) {
    const key = `approve:${clip.id}`;
    setBusyKey(key);
    const result = await approveSuggestedClip(clip.id);
    setBusyKey(null);
    if (!result.ok) {
      toast.error(result.error);
      return;
    }
    toast.success("Clip extraction started. It will appear in Footage when ready.");
    router.refresh();
  }

  async function handleReject(clip: SuggestedClip) {
    const key = `reject:${clip.id}`;
    setBusyKey(key);
    const result = await rejectSuggestedClip(clip.id);
    setBusyKey(null);
    if (!result.ok) {
      toast.error(result.error);
      return;
    }
    toast.success("Suggestion rejected.");
    router.refresh();
  }

  async function handleRetry(job: JobBrief) {
    const key = `retry:${job.id}`;
    setBusyKey(key);
    const result = await retryClipJob(job.id);
    setBusyKey(null);
    if (!result.ok) {
      toast.error(result.error);
      return;
    }
    toast.success("Job queued again.");
    router.refresh();
  }

  const aiReady = features === null || features.ai.status === "configured";
  const transcriptionReady =
    features === null || features.transcription.status === "configured";

  const selectedTranscript = selectedSource ? transcriptState(selectedSource) : "missing";
  const selectedClips = selectedSource
    ? (suggestionsBySource.get(selectedSource.id) ?? [])
    : [];
  const visibleClips = selectedClips.filter(
    (clip) => showRejected || clip.status !== "rejected",
  );
  const rejectedCount = selectedClips.filter((clip) => clip.status === "rejected").length;
  const selectedSuggestJob =
    selectedSource?.job && selectedSource.job.kind === "suggest_clips"
      ? selectedSource.job
      : null;
  const selectedSuggestActive = isJobActive(selectedSuggestJob);
  const selectedSuggestFailed = selectedSuggestJob?.status === "failed";

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="flex items-start gap-3">
          <div className="grid size-10 shrink-0 place-items-center rounded-xl border border-violet-400/20 bg-violet-500/10 text-violet-300">
            <Scissors className="size-5" />
          </div>
          <div className="min-w-0">
            <h1 className="text-2xl font-semibold tracking-tight text-zinc-50">Repurpose</h1>
            <p className="mt-1 max-w-2xl text-sm leading-relaxed text-muted-foreground">
              Turn long-form videos into short clips. Find clip ideas from the
              transcript, save the best ones to Footage and use them in production.
            </p>
            <p className="mt-1 text-xs text-muted-foreground/80">Project · {projectName}</p>
          </div>
        </div>
        <Button
          asChild
          variant="outline"
          size="sm"
          className="h-8 gap-1.5 border-white/10 bg-white/[0.03]"
        >
          <Link href="/footage">
            <Film className="size-3.5" /> Open Footage
          </Link>
        </Button>
      </div>

      {!aiReady && features && (
        <div className="flex items-start gap-3 rounded-xl border border-amber-400/20 bg-amber-500/[0.06] px-4 py-3 text-sm">
          <CircleAlert className="mt-0.5 size-4 shrink-0 text-amber-300" />
          <div className="space-y-1">
            <p className="font-medium text-amber-100">Clip suggestions need Gemini</p>
            <p className="text-xs leading-relaxed text-amber-200/80">
              {features.ai.detail ||
                "Set GEMINI_API_KEY in backend/.env and restart the backend to turn on clip suggestions."}
            </p>
          </div>
        </div>
      )}

      {!transcriptionReady && features && (
        <div className="flex items-start gap-3 rounded-xl border border-amber-400/20 bg-amber-500/[0.06] px-4 py-3 text-sm">
          <CircleAlert className="mt-0.5 size-4 shrink-0 text-amber-300" />
          <div className="space-y-1">
            <p className="font-medium text-amber-100">Transcription is off</p>
            <p className="text-xs leading-relaxed text-amber-200/80">
              {features.transcription.detail ||
                "Clip suggestions need a transcript. Turn on TRANSCRIPTION_ENABLED on the backend."}
            </p>
          </div>
        </div>
      )}

      {initialError && (
        <div className="flex items-start gap-3 rounded-xl border border-red-400/20 bg-red-500/[0.07] px-4 py-3 text-sm">
          <CircleAlert className="mt-0.5 size-4 shrink-0 text-red-300" />
          <div className="space-y-1">
            <p className="font-medium text-red-100">Could not load clip suggestions</p>
            <p className="text-xs leading-relaxed text-red-200/80">{initialError}</p>
          </div>
        </div>
      )}

      {sources.length === 0 && !initialError ? (
        <div className="relative overflow-hidden rounded-2xl border border-dashed border-white/[0.1] bg-card/50 px-6 py-14 text-center">
          <div className="pointer-events-none absolute left-1/2 top-0 h-40 w-[420px] -translate-x-1/2 rounded-full bg-violet-600/10 blur-3xl" />
          <div className="relative mx-auto flex max-w-md flex-col items-center gap-3">
            <div className="grid size-12 place-items-center rounded-2xl border border-white/[0.08] bg-white/[0.03] text-violet-300">
              <Scissors className="size-5" />
            </div>
            <div className="space-y-1.5">
              <h2 className="text-base font-medium text-zinc-100">No long-form videos ready</h2>
              <p className="text-sm leading-relaxed text-muted-foreground">
                Add a long-form video in Footage. When it is ready and transcribed,
                it appears here so you can find short clips inside it.
              </p>
            </div>
            <Button
              asChild
              variant="outline"
              size="sm"
              className="h-8 border-white/10 bg-white/[0.03]"
            >
              <Link href="/footage">Go to Footage</Link>
            </Button>
          </div>
        </div>
      ) : (
        <div className="grid gap-5 lg:grid-cols-[minmax(0,340px)_minmax(0,1fr)]">
          <aside className="space-y-2.5">
            <div className="flex items-center justify-between px-1">
              <h2 className="text-xs font-medium uppercase tracking-wider text-muted-foreground">
                Long-form sources
              </h2>
              <span className="text-[11px] text-muted-foreground">
                {sources.length} {sources.length === 1 ? "video" : "videos"}
              </span>
            </div>
            {sources.map((source) => (
              <SourceCard
                key={source.id}
                source={source}
                selected={selectedSource?.id === source.id}
                suggestionCount={(suggestionsBySource.get(source.id) ?? []).length}
                busy={busyKey !== null}
                onSelect={() => setSelectedId(source.id)}
                onSuggest={() => void handleSuggest(source)}
              />
            ))}
          </aside>

          <section className="min-w-0 space-y-4">
            {selectedSource ? (
              <>
                <Card className="gap-0 border-white/[0.07] bg-card/60 p-4">
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <h2 className="text-base font-medium text-zinc-100">
                          {assetName(selectedSource)}
                        </h2>
                        <Badge
                          variant="secondary"
                          className="bg-white/[0.06] text-[11px] text-zinc-300"
                        >
                          {formatDuration(selectedSource.duration_seconds)}
                        </Badge>
                        {selectedSource.orientation !== "unknown" && (
                          <Badge
                            variant="secondary"
                            className="bg-white/[0.06] text-[11px] capitalize text-zinc-300"
                          >
                            {selectedSource.orientation}
                          </Badge>
                        )}
                      </div>
                      <p className="mt-0.5 truncate text-xs text-muted-foreground">
                        {selectedSource.filename}
                      </p>
                    </div>
                    <Button
                      size="sm"
                      className="h-8 gap-1.5 bg-zinc-50 text-zinc-950 hover:bg-zinc-200"
                      disabled={
                        selectedTranscript !== "ready" ||
                        selectedSuggestActive ||
                        busyKey !== null
                      }
                      onClick={() => void handleSuggest(selectedSource)}
                    >
                      {selectedSuggestActive ? (
                        <Loader2 className="size-3.5 animate-spin" />
                      ) : (
                        <Sparkles className="size-3.5" />
                      )}
                      {selectedSuggestActive
                        ? `Finding clips ${selectedSuggestJob?.progress ?? 0}%`
                        : selectedClips.length > 0
                          ? "Find clips again"
                          : "Find clips"}
                    </Button>
                  </div>

                  {selectedSuggestActive && (
                    <div className="mt-3 space-y-1.5">
                      <p className="text-xs text-sky-300">
                        Reading the transcript and finding clip ideas…
                      </p>
                      <div className="h-1.5 overflow-hidden rounded bg-white/[0.06]">
                        <div
                          className="h-full bg-sky-400 transition-all"
                          style={{ width: `${selectedSuggestJob?.progress ?? 0}%` }}
                        />
                      </div>
                    </div>
                  )}

                  {selectedSuggestFailed && !selectedSuggestActive && (
                    <div className="mt-3 flex flex-wrap items-center gap-2 rounded-lg border border-red-400/20 bg-red-500/[0.07] px-3 py-2">
                      <p className="flex min-w-0 flex-1 items-start gap-2 text-xs leading-relaxed text-red-200">
                        <CircleAlert className="mt-0.5 size-3.5 shrink-0" />
                        <span>
                          {selectedSuggestJob?.error || "Clip suggestions failed."}
                        </span>
                      </p>
                      <Button
                        size="sm"
                        variant="outline"
                        className="h-7 gap-1.5 border-white/10 bg-white/[0.03]"
                        disabled={busyKey !== null || !selectedSuggestJob}
                        onClick={() => selectedSuggestJob && void handleRetry(selectedSuggestJob)}
                      >
                        <RefreshCw
                          className={cn(
                            "size-3.5",
                            busyKey?.startsWith("retry:") && "animate-spin",
                          )}
                        />{" "}
                        Retry
                      </Button>
                    </div>
                  )}

                  {selectedTranscript === "transcribing" && (
                    <p className="mt-3 flex items-center gap-1.5 text-xs text-sky-300">
                      <Loader2 className="size-3.5 animate-spin" /> Transcription is still
                      running. Clip ideas appear after it finishes.
                    </p>
                  )}
                  {selectedTranscript === "missing" && (
                    <p className="mt-3 text-xs leading-relaxed text-muted-foreground">
                      This video has no transcript yet. Clip ideas need speech in the
                      video. Wait for transcription, or use a video with speech.
                    </p>
                  )}
                </Card>

                <div className="flex flex-wrap items-center justify-between gap-2 px-1">
                  <h2 className="text-xs font-medium uppercase tracking-wider text-muted-foreground">
                    Clip ideas · {visibleClips.length}
                  </h2>
                  {rejectedCount > 0 && (
                    <button
                      type="button"
                      className="cursor-pointer text-[11px] text-muted-foreground underline-offset-2 hover:text-zinc-300 hover:underline"
                      onClick={() => setShowRejected((value) => !value)}
                    >
                      {showRejected ? "Hide rejected" : `Show rejected (${rejectedCount})`}
                    </button>
                  )}
                </div>

                {selectedSuggestActive && selectedClips.length === 0 && (
                  <Card className="flex items-center gap-3 border-white/[0.07] bg-card/40 p-4 text-sm text-sky-200">
                    <Loader2 className="size-4 animate-spin" />
                    Gemini is reading the transcript and choosing clip moments…
                  </Card>
                )}

                {!selectedSuggestActive && visibleClips.length === 0 && (
                  <div className="rounded-2xl border border-dashed border-white/[0.1] bg-card/40 px-6 py-10 text-center">
                    <div className="mx-auto flex max-w-sm flex-col items-center gap-2.5">
                      <div className="grid size-10 place-items-center rounded-xl border border-white/[0.08] bg-white/[0.03] text-violet-300">
                        <Sparkles className="size-4" />
                      </div>
                      <h3 className="text-sm font-medium text-zinc-100">
                        {selectedClips.length === 0 ? "No clip ideas yet" : "All ideas are hidden"}
                      </h3>
                      <p className="text-xs leading-relaxed text-muted-foreground">
                        {selectedClips.length === 0
                          ? selectedTranscript === "ready"
                            ? "Click Find clips to get suggestions from the transcript. Each idea snaps to real transcript lines and a 15–90 second range."
                            : "When the transcript is ready, click Find clips to get suggestions."
                          : "Show rejected ideas to bring one back."}
                      </p>
                    </div>
                  </div>
                )}

                {visibleClips.map((clip) => {
                  const savedAsset = clip.footage_id
                    ? (assets.find((asset) => asset.id === clip.footage_id) ?? null)
                    : null;
                  return (
                    <SuggestionCard
                      key={clip.id}
                      clip={clip}
                      savedAsset={savedAsset}
                      busy={busyKey === `approve:${clip.id}` || busyKey === `reject:${clip.id}` || busyKey === `retry:${clip.job?.id ?? ""}`}
                      onApprove={() => void handleApprove(clip)}
                      onReject={() => void handleReject(clip)}
                      onRetry={(job) => void handleRetry(job)}
                      onPreview={setPreviewAsset}
                    />
                  );
                })}
              </>
            ) : null}
          </section>
        </div>
      )}

      <Dialog
        open={previewAsset !== null}
        onOpenChange={(open) => {
          if (!open) setPreviewAsset(null);
        }}
      >
        <DialogContent className="max-h-[92vh] gap-0 overflow-y-auto p-0 sm:max-w-3xl">
          {previewAsset && (
            <>
              <DialogHeader className="border-b border-white/[0.06] px-5 py-4 pr-12">
                <DialogTitle className="truncate text-base">
                  {assetName(previewAsset)}
                </DialogTitle>
                <DialogDescription className="text-xs">
                  Saved clip · {formatDuration(previewAsset.duration_seconds)}
                </DialogDescription>
              </DialogHeader>
              <div className="bg-black">
                {previewAsset.proxy_storage_key ? (
                  <video
                    key={previewAsset.id}
                    className="mx-auto max-h-[60vh] w-full"
                    controls
                    playsInline
                    preload="metadata"
                    poster={
                      previewAsset.thumbnail_storage_key
                        ? `/api/footage/${previewAsset.id}/thumbnail`
                        : undefined
                    }
                    src={`/api/footage/${previewAsset.id}/proxy`}
                  />
                ) : (
                  <div className="flex h-56 items-center justify-center text-sm text-zinc-400">
                    Preview video is not ready yet.
                  </div>
                )}
              </div>
              <DialogFooter className="border-t border-white/[0.06] px-5 py-3">
                <Button
                  asChild
                  variant="outline"
                  size="sm"
                  className="h-8 gap-1.5 border-white/10 bg-white/[0.03]"
                >
                  <Link href="/footage">
                    <Film className="size-3.5" /> Open Footage
                  </Link>
                </Button>
              </DialogFooter>
            </>
          )}
        </DialogContent>
      </Dialog>
    </div>
  );
}
