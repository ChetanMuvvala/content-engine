"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { toast } from "sonner";
import {
  Bookmark,
  BookmarkCheck,
  Check,
  CircleAlert,
  ExternalLink,
  Flame,
  Link2,
  Loader2,
  Plus,
  Radar,
  RefreshCw,
  Trash2,
  TrendingUp,
  UserRound,
} from "lucide-react";
import {
  AlertDialog,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import {
  addCreator,
  createVideoReference,
  deleteCreator,
  getResearchState,
  importVideo,
  syncCreator,
} from "@/lib/actions/research";
import { saveItem } from "@/lib/actions/saved";
import type {
  Creator,
  FeaturesHealth,
  JobBrief,
  ResearchStats,
  ResearchVideo,
  ResearchVideoSort,
} from "@/lib/api/types";
import { cn } from "@/lib/utils";

interface ResearchViewProps {
  projectId: string;
  projectName: string;
  initialSort: ResearchVideoSort;
  initialCreators: Creator[];
  initialCreatorsTotal: number;
  initialVideos: ResearchVideo[];
  initialStats: ResearchStats;
  initialTotal: number;
  features: FeaturesHealth | null;
  initialError: string | null;
}

const SORTS: Array<{ value: ResearchVideoSort; label: string }> = [
  { value: "outlier", label: "Outliers" },
  { value: "views", label: "Most views" },
  { value: "date", label: "Newest" },
];

const EMPTY_STATS: ResearchStats = {
  creators: 0,
  videos: 0,
  outliers: 0,
  above_average: 0,
};

function isJobActive(job: JobBrief | null | undefined): boolean {
  return job !== null && job !== undefined && (job.status === "queued" || job.status === "running");
}

function formatCount(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "—";
  const abs = Math.abs(value);
  if (abs >= 1_000_000_000) return `${(value / 1_000_000_000).toFixed(1).replace(/\.0$/, "")}B`;
  if (abs >= 1_000_000) return `${(value / 1_000_000).toFixed(1).replace(/\.0$/, "")}M`;
  if (abs >= 1_000) return `${(value / 1_000).toFixed(1).replace(/\.0$/, "")}K`;
  return String(Math.round(value));
}

function formatPercent(rate: number | null | undefined): string {
  if (rate === null || rate === undefined || !Number.isFinite(rate)) return "—";
  return `${(rate * 100).toFixed(1)}%`;
}

function formatClock(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined || !Number.isFinite(seconds)) return "—";
  const total = Math.max(0, Math.round(seconds));
  const minutes = Math.floor(total / 60);
  const rest = total % 60;
  return `${minutes}:${String(rest).padStart(2, "0")}`;
}

function formatDate(value: string | null | undefined): string {
  if (!value) return "—";
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return "—";
  return parsed.toISOString().slice(0, 10);
}

function formatMultiplier(score: number | null | undefined): string {
  if (score === null || score === undefined || !Number.isFinite(score)) return "";
  return `${score.toFixed(1)}×`;
}

function creatorLabel(creator: Pick<Creator, "handle" | "display_name" | "platform_account_id">): string {
  return creator.handle || creator.display_name || creator.platform_account_id;
}

function outlierMeta(video: ResearchVideo): { label: string; className: string } {
  switch (video.outlier_label) {
    case "outlier":
      return {
        label: `Outlier ${formatMultiplier(video.outlier_score)}`,
        className: "border-amber-400/30 bg-amber-500/20 text-amber-100",
      };
    case "above_average":
      return {
        label: `Above avg ${formatMultiplier(video.outlier_score)}`,
        className: "border-emerald-400/25 bg-emerald-500/15 text-emerald-200",
      };
    case "normal":
      return {
        label: `Normal ${formatMultiplier(video.outlier_score)}`,
        className: "border-white/10 bg-white/[0.04] text-zinc-300",
      };
    default:
      return {
        label: "Not rated",
        className: "border-white/[0.08] bg-white/[0.03] text-zinc-500",
      };
  }
}

export function ResearchView({
  projectId,
  projectName,
  initialSort,
  initialCreators,
  initialCreatorsTotal,
  initialVideos,
  initialStats,
  initialTotal,
  features,
  initialError,
}: ResearchViewProps) {
  const [creators, setCreators] = useState<Creator[]>(initialCreators);
  const [videos, setVideos] = useState<ResearchVideo[]>(initialVideos);
  const [stats, setStats] = useState<ResearchStats>(initialStats);
  const [creatorsTotal, setCreatorsTotal] = useState(initialCreatorsTotal);
  const [total, setTotal] = useState(initialTotal);
  const [sort, setSort] = useState<ResearchVideoSort>(initialSort);
  const [loadingSort, setLoadingSort] = useState(false);
  const [accountDraft, setAccountDraft] = useState("");
  const [adding, setAdding] = useState(false);
  const [importDraft, setImportDraft] = useState("");
  const [importing, setImporting] = useState(false);
  const [syncingId, setSyncingId] = useState<string | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<Creator | null>(null);
  const [saveBusyId, setSaveBusyId] = useState<string | null>(null);
  const [referenceBusyId, setReferenceBusyId] = useState<string | null>(null);
  const [referenceIds, setReferenceIds] = useState<Record<string, string>>({});
  const [error, setError] = useState<string | null>(null);

  const youtubeConfigured = features?.youtube?.status === "configured";
  const activeSync = creators.some((creator) => isJobActive(creator.job));

  const applyState = useCallback(
    (data: Awaited<ReturnType<typeof getResearchState>>) => {
      if (!data.ok) return;
      setCreators(data.data.creators.items);
      setCreatorsTotal(data.data.creators.total);
      setVideos(data.data.videos.items);
      setStats(data.data.videos.stats);
      setTotal(data.data.videos.total);
    },
    [],
  );

  const refresh = useCallback(
    async (nextSort: ResearchVideoSort = sort) => {
      const result = await getResearchState({ projectId, sort: nextSort });
      applyState(result);
      if (!result.ok) {
        toast.error(result.error);
      }
    },
    [applyState, projectId, sort],
  );

  useEffect(() => {
    if (!activeSync) return;
    const timer = window.setInterval(() => {
      void getResearchState({ projectId, sort }).then(applyState);
    }, 2500);
    return () => window.clearInterval(timer);
  }, [activeSync, applyState, projectId, sort]);

  async function handleAddCreator() {
    const account = accountDraft.trim();
    if (!account) {
      toast.error("Enter a channel handle, URL or name.");
      return;
    }
    setAdding(true);
    setError(null);
    const result = await addCreator({ projectId, account });
    setAdding(false);
    if (!result.ok) {
      setError(result.error);
      toast.error(result.error);
      return;
    }
    setAccountDraft("");
    toast.success("Creator added. Syncing videos…");
    await refresh();
  }

  async function handleImportVideo() {
    const url = importDraft.trim();
    if (!url) {
      toast.error("Enter a YouTube video link.");
      return;
    }
    setImporting(true);
    setError(null);
    const result = await importVideo({ projectId, url });
    setImporting(false);
    if (!result.ok) {
      setError(result.error);
      toast.error(result.error);
      return;
    }
    setImportDraft("");
    toast.success("Video imported. Syncing the channel…");
    await refresh();
  }

  async function handleSync(creator: Creator) {
    setSyncingId(creator.id);
    const result = await syncCreator(creator.id);
    setSyncingId(null);
    if (!result.ok) {
      toast.error(result.error);
      return;
    }
    toast.success(`Sync queued for ${creatorLabel(creator)}.`);
    await refresh();
  }

  async function confirmDeleteCreator() {
    if (!deleteTarget || deletingId) return;
    const target = deleteTarget;
    setDeletingId(target.id);
    const result = await deleteCreator(target.id);
    setDeletingId(null);
    if (!result.ok) {
      toast.error(result.error);
      return;
    }
    setDeleteTarget(null);
    toast.success("Creator removed.");
    await refresh();
  }

  async function handleSaveVideo(video: ResearchVideo) {
    setSaveBusyId(video.id);
    const result = await saveItem({
      projectId,
      itemType: "outlier_video",
      creatorVideoId: video.id,
    });
    setSaveBusyId(null);
    if (!result.ok) {
      toast.error(result.error);
      return;
    }
    setVideos((previous) =>
      previous.map((item) => (item.id === video.id ? { ...item, saved: true } : item)),
    );
    toast.success("Saved to your collection.");
  }

  async function handleUseAsReference(video: ResearchVideo) {
    setReferenceBusyId(video.id);
    const result = await createVideoReference({ projectId, videoId: video.id });
    setReferenceBusyId(null);
    if (!result.ok) {
      toast.error(result.error);
      return;
    }
    setReferenceIds((previous) => ({ ...previous, [video.id]: result.data.reference.id }));
    toast.success("Added to References as a YouTube link.");
  }

  async function handleSort(next: ResearchVideoSort) {
    if (next === sort || loadingSort) return;
    setSort(next);
    setLoadingSort(true);
    const result = await getResearchState({ projectId, sort: next });
    setLoadingSort(false);
    if (!result.ok) {
      toast.error(result.error);
      return;
    }
    applyState(result);
  }

  const displayStats = stats ?? EMPTY_STATS;

  return (
    <div className="space-y-5">
      <div className="flex items-start gap-3">
        <div className="grid size-10 shrink-0 place-items-center rounded-xl border border-violet-400/20 bg-violet-500/10 text-violet-300">
          <Radar className="size-5" />
        </div>
        <div className="min-w-0">
          <h1 className="text-2xl font-semibold tracking-tight text-zinc-50">Research</h1>
          <p className="mt-1 max-w-2xl text-sm leading-relaxed text-muted-foreground">
            Track YouTube creators and find outlier videos. The outlier score
            compares a video&apos;s views with the creator&apos;s median views
            in recent uploads.
          </p>
          <p className="mt-1 text-xs text-muted-foreground/80">
            Project · {projectName} · {total} {total === 1 ? "video" : "videos"} ·{" "}
            {creatorsTotal} {creatorsTotal === 1 ? "creator" : "creators"}
          </p>
        </div>
      </div>

      {features && !youtubeConfigured && (
        <div className="flex items-start gap-3 rounded-xl border border-amber-400/20 bg-amber-500/[0.06] px-4 py-3 text-sm">
          <CircleAlert className="mt-0.5 size-4 shrink-0 text-amber-300" />
          <div className="space-y-1">
            <p className="font-medium text-amber-100">YouTube research is not configured</p>
            <p className="text-xs leading-relaxed text-amber-200/80">
              {features.youtube?.detail ||
                "Set YOUTUBE_API_KEY on the backend to track YouTube creators and import video links."}
            </p>
          </div>
        </div>
      )}

      {initialError && (
        <div className="flex items-start gap-3 rounded-xl border border-red-400/20 bg-red-500/[0.07] px-4 py-3 text-sm">
          <CircleAlert className="mt-0.5 size-4 shrink-0 text-red-300" />
          <div className="space-y-1">
            <p className="font-medium text-red-100">Could not load research data</p>
            <p className="text-xs leading-relaxed text-red-200/80">{initialError}</p>
          </div>
        </div>
      )}

      {error && (
        <div className="flex items-start gap-3 rounded-xl border border-red-400/20 bg-red-500/[0.07] px-4 py-3 text-sm">
          <CircleAlert className="mt-0.5 size-4 shrink-0 text-red-300" />
          <div className="min-w-0 space-y-1">
            <p className="font-medium text-red-100">Request failed</p>
            <p className="break-words text-xs leading-relaxed text-red-200/80">{error}</p>
          </div>
        </div>
      )}

      <div className="grid gap-5 lg:grid-cols-[minmax(0,330px)_minmax(0,1fr)]">
        <aside className="min-w-0 space-y-4">
          <Card className="gap-0 border-white/[0.07] bg-card/60 p-4">
            <div className="flex items-start gap-3">
              <div className="grid size-9 shrink-0 place-items-center rounded-xl border border-white/[0.08] bg-white/[0.03] text-violet-300">
                <Plus className="size-4" />
              </div>
              <div className="min-w-0 flex-1">
                <h2 className="text-sm font-medium text-zinc-100">Track a creator</h2>
                <p className="mt-1 text-xs leading-relaxed text-muted-foreground">
                  Add a YouTube handle (@name), channel URL or search name.
                </p>
              </div>
            </div>
            <div className="mt-3 flex items-center gap-2">
              <Input
                aria-label="Creator handle or URL"
                value={accountDraft}
                onChange={(event) => setAccountDraft(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === "Enter" && youtubeConfigured && !adding) {
                    void handleAddCreator();
                  }
                }}
                placeholder="@channel or URL"
                disabled={!youtubeConfigured}
                className="h-8 min-w-0 flex-1 border-white/[0.08] bg-white/[0.03] text-xs"
              />
              <Button
                size="sm"
                className="h-8 shrink-0 gap-1.5 bg-zinc-50 text-zinc-950 hover:bg-zinc-200"
                disabled={!youtubeConfigured || adding || !accountDraft.trim()}
                onClick={() => void handleAddCreator()}
              >
                {adding ? (
                  <Loader2 className="size-3.5 animate-spin" />
                ) : (
                  <Plus className="size-3.5" />
                )}
                Add creator
              </Button>
            </div>
          </Card>

          <Card className="gap-0 border-white/[0.07] bg-card/60 p-4">
            <div className="flex items-start gap-3">
              <div className="grid size-9 shrink-0 place-items-center rounded-xl border border-white/[0.08] bg-white/[0.03] text-violet-300">
                <Link2 className="size-4" />
              </div>
              <div className="min-w-0 flex-1">
                <h2 className="text-sm font-medium text-zinc-100">Import a video link</h2>
                <p className="mt-1 text-xs leading-relaxed text-muted-foreground">
                  Paste a public YouTube link. It is added with its channel and stats.
                </p>
              </div>
            </div>
            <div className="mt-3 flex items-center gap-2">
              <Input
                aria-label="YouTube video URL"
                value={importDraft}
                onChange={(event) => setImportDraft(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === "Enter" && youtubeConfigured && !importing) {
                    void handleImportVideo();
                  }
                }}
                placeholder="https://youtube.com/watch?v=…"
                disabled={!youtubeConfigured}
                className="h-8 min-w-0 flex-1 border-white/[0.08] bg-white/[0.03] text-xs"
              />
              <Button
                size="sm"
                variant="secondary"
                className="h-8 shrink-0 gap-1.5"
                disabled={!youtubeConfigured || importing || !importDraft.trim()}
                onClick={() => void handleImportVideo()}
              >
                {importing ? (
                  <Loader2 className="size-3.5 animate-spin" />
                ) : (
                  <Link2 className="size-3.5" />
                )}
                Import video
              </Button>
            </div>
          </Card>

          <div>
            <div className="mb-2 flex items-center justify-between px-1">
              <p className="text-[11px] font-semibold uppercase tracking-[0.16em] text-zinc-500">
                Creators
              </p>
              <span className="text-[11px] text-muted-foreground">{creatorsTotal}</span>
            </div>
            {creators.length === 0 ? (
              <div className="rounded-xl border border-dashed border-white/[0.1] bg-white/[0.02] px-3 py-5 text-center text-xs leading-relaxed text-muted-foreground">
                No creators tracked yet. Add a YouTube handle or channel URL above.
              </div>
            ) : (
              <div className="space-y-2">
                {creators.map((creator) => {
                  const active = isJobActive(creator.job);
                  const label = creatorLabel(creator);
                  return (
                    <Card
                      key={creator.id}
                      className="gap-0 border-white/[0.07] bg-card/60 p-3"
                    >
                      <div className="flex items-start gap-3">
                        <span className="block size-9 shrink-0 overflow-hidden rounded-full border border-white/[0.08] bg-black/40">
                          {creator.avatar_url ? (
                            // eslint-disable-next-line @next/next/no-img-element -- public YouTube avatar URL
                            <img
                              src={creator.avatar_url}
                              alt=""
                              className="h-full w-full object-cover"
                              loading="lazy"
                              referrerPolicy="no-referrer"
                            />
                          ) : (
                            <span className="flex h-full w-full items-center justify-center">
                              <UserRound className="size-4 text-zinc-600" />
                            </span>
                          )}
                        </span>
                        <div className="min-w-0 flex-1">
                          <p className="truncate text-sm font-medium text-zinc-100">
                            {creator.display_name || label}
                          </p>
                          <p className="truncate text-[11px] text-muted-foreground">
                            {label}
                            {creator.platform !== "youtube" ? ` · ${creator.platform}` : ""}
                          </p>
                          <p className="mt-0.5 truncate text-[11px] text-muted-foreground/80">
                            {creator.follower_count !== null
                              ? `${formatCount(creator.follower_count)} followers`
                              : "Follower count hidden"}
                            {" · median "}
                            {formatCount(creator.median_views)} views
                          </p>
                        </div>
                      </div>

                      <div className="mt-2 flex flex-wrap items-center justify-between gap-2">
                        <span
                          className={cn(
                            "inline-flex min-w-0 items-center gap-1.5 text-[11px]",
                            creator.status === "error"
                              ? "text-red-300"
                              : active
                                ? "text-sky-300"
                                : "text-muted-foreground",
                          )}
                        >
                          {active && <Loader2 className="size-3 shrink-0 animate-spin" />}
                          {creator.status === "error" ? (
                            <span className="line-clamp-2 break-words">
                              {creator.sync_error || "Sync failed."}
                            </span>
                          ) : active ? (
                            <span>Syncing {creator.job?.progress ?? 0}%</span>
                          ) : creator.last_synced_at ? (
                            <span>
                              Synced {formatDate(creator.last_synced_at)} · {creator.video_count}{" "}
                              {creator.video_count === 1 ? "video" : "videos"}
                            </span>
                          ) : (
                            <span>Not synced yet</span>
                          )}
                        </span>
                        <div className="flex shrink-0 items-center gap-1">
                          <Button
                            size="sm"
                            variant="secondary"
                            className="h-7 gap-1.5"
                            disabled={!youtubeConfigured || active || syncingId === creator.id}
                            onClick={() => void handleSync(creator)}
                          >
                            {syncingId === creator.id || active ? (
                              <Loader2 className="size-3 animate-spin" />
                            ) : (
                              <RefreshCw className="size-3" />
                            )}
                            Sync
                          </Button>
                          <Button
                            size="icon-sm"
                            variant="ghost"
                            aria-label={`Delete creator ${label}`}
                            title="Delete creator"
                            disabled={deletingId === creator.id}
                            className="text-zinc-500 hover:bg-red-500/10 hover:text-red-300"
                            onClick={() => setDeleteTarget(creator)}
                          >
                            <Trash2 className="size-3.5" />
                          </Button>
                        </div>
                      </div>
                    </Card>
                  );
                })}
              </div>
            )}
          </div>
        </aside>

        <section className="min-w-0 space-y-4">
          <Card className="gap-0 border-white/[0.07] bg-card/60 p-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <p className="text-[10px] font-semibold uppercase tracking-[0.18em] text-violet-300/80">
                  Outlier videos
                </p>
                <h2 className="mt-0.5 text-base font-semibold tracking-tight text-zinc-50">
                  {total} {total === 1 ? "video" : "videos"} from tracked creators
                </h2>
              </div>
              <div className="flex flex-wrap items-center gap-1 rounded-lg border border-white/[0.06] bg-white/[0.02] p-1">
                {SORTS.map((option) => (
                  <button
                    key={option.value}
                    type="button"
                    onClick={() => void handleSort(option.value)}
                    aria-pressed={sort === option.value}
                    className={cn(
                      "cursor-pointer rounded-md px-2.5 py-1 text-xs transition-colors",
                      sort === option.value
                        ? "bg-white/[0.1] font-medium text-zinc-100"
                        : "text-muted-foreground hover:text-zinc-200",
                    )}
                  >
                    {option.label}
                  </button>
                ))}
                {loadingSort && <Loader2 className="mr-1 size-3.5 animate-spin text-violet-300" />}
              </div>
            </div>

            <div className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-4">
              <div className="rounded-lg border border-white/[0.06] bg-white/[0.02] px-3 py-2">
                <p className="text-[10px] font-semibold uppercase tracking-[0.14em] text-zinc-500">
                  Creators
                </p>
                <p className="mt-0.5 text-lg font-semibold text-zinc-50">
                  {displayStats.creators}
                </p>
              </div>
              <div className="rounded-lg border border-white/[0.06] bg-white/[0.02] px-3 py-2">
                <p className="text-[10px] font-semibold uppercase tracking-[0.14em] text-zinc-500">
                  Videos
                </p>
                <p className="mt-0.5 text-lg font-semibold text-zinc-50">
                  {displayStats.videos}
                </p>
              </div>
              <div className="rounded-lg border border-amber-400/15 bg-amber-500/[0.05] px-3 py-2">
                <p className="flex items-center gap-1 text-[10px] font-semibold uppercase tracking-[0.14em] text-amber-200/75">
                  <Flame className="size-3" /> Outliers
                </p>
                <p className="mt-0.5 text-lg font-semibold text-amber-100">
                  {displayStats.outliers}
                </p>
              </div>
              <div className="rounded-lg border border-emerald-400/15 bg-emerald-500/[0.05] px-3 py-2">
                <p className="flex items-center gap-1 text-[10px] font-semibold uppercase tracking-[0.14em] text-emerald-200/75">
                  <TrendingUp className="size-3" /> Above average
                </p>
                <p className="mt-0.5 text-lg font-semibold text-emerald-100">
                  {displayStats.above_average}
                </p>
              </div>
            </div>
            <p className="mt-2.5 text-[11px] leading-relaxed text-muted-foreground">
              Outlier score = views ÷ creator median views (newest 30 uploads in the
              last 90 days, at least 5 videos with views). 3× or more is an outlier;
              1.5× or more is above average.
            </p>
          </Card>

          {videos.length === 0 ? (
            <Card className="border-dashed border-white/[0.12] bg-card/40 px-5 py-10 text-center">
              <div className="mx-auto flex max-w-md flex-col items-center gap-2.5">
                <div className="grid size-10 place-items-center rounded-xl border border-white/[0.08] bg-white/[0.03] text-violet-300">
                  <Radar className="size-4" />
                </div>
                <h2 className="text-sm font-medium text-zinc-100">No research videos yet</h2>
                <p className="text-xs leading-relaxed text-muted-foreground">
                  Add a YouTube creator or import a video link. The worker syncs
                  the channel, stores public metrics and computes outlier scores.
                </p>
              </div>
            </Card>
          ) : (
            <div className="space-y-3">
              {videos.map((video) => {
                const badge = outlierMeta(video);
                const creator = video.creator;
                const handle = creator.handle || creator.display_name || "Unknown creator";
                const referenceId = referenceIds[video.id];
                return (
                  <Card
                    key={video.id}
                    className="gap-0 border-white/[0.07] bg-card/60 p-3.5"
                  >
                    <div className="flex flex-wrap gap-3 sm:flex-nowrap">
                      <a
                        href={video.url ?? "#"}
                        target="_blank"
                        rel="noreferrer"
                        className="block h-20 w-36 shrink-0 overflow-hidden rounded-lg border border-white/[0.06] bg-black/40"
                        aria-label={`Open ${video.title ?? "video"} on YouTube`}
                      >
                        {video.thumbnail_url ? (
                          // eslint-disable-next-line @next/next/no-img-element -- public YouTube thumbnail URL
                          <img
                            src={video.thumbnail_url}
                            alt=""
                            className="h-full w-full object-cover"
                            loading="lazy"
                            referrerPolicy="no-referrer"
                          />
                        ) : (
                          <span className="flex h-full w-full items-center justify-center">
                            <Radar className="size-5 text-zinc-700" />
                          </span>
                        )}
                      </a>
                      <div className="min-w-0 flex-1">
                        <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                          <Badge className={cn("border text-[10px]", badge.className)}>
                            {badge.label}
                          </Badge>
                          <span className="truncate text-[11px] text-muted-foreground">
                            {handle}
                            {creator.display_name && creator.handle
                              ? ` · ${creator.display_name}`
                              : ""}
                          </span>
                          {video.published_at && (
                            <span className="text-[11px] text-muted-foreground/70">
                              · {formatDate(video.published_at)}
                            </span>
                          )}
                        </div>
                        <h3 className="mt-1 line-clamp-2 text-sm font-medium leading-snug text-zinc-100">
                          {video.title || "Untitled video"}
                        </h3>
                        <div className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-muted-foreground">
                          <span>{formatCount(video.views)} views</span>
                          <span>{formatCount(video.likes)} likes</span>
                          <span>{formatCount(video.comments)} comments</span>
                          <span>Engagement {formatPercent(video.engagement_rate)}</span>
                          <span>{formatClock(video.duration_seconds)}</span>
                        </div>
                        <div className="mt-2.5 flex flex-wrap items-center gap-2">
                          {video.url && (
                            <a
                              href={video.url}
                              target="_blank"
                              rel="noreferrer"
                              className="inline-flex h-7 items-center gap-1.5 rounded-lg border border-white/[0.08] bg-white/[0.03] px-2.5 text-xs text-zinc-200 transition-colors hover:bg-white/[0.07]"
                            >
                              <ExternalLink className="size-3" />
                              YouTube
                            </a>
                          )}
                          {video.saved ? (
                            <Badge className="border border-emerald-400/25 bg-emerald-500/15 text-[11px] text-emerald-200">
                              <BookmarkCheck className="size-3" /> Saved
                            </Badge>
                          ) : (
                            <Button
                              size="sm"
                              variant="secondary"
                              className="h-7 gap-1.5"
                              disabled={saveBusyId === video.id}
                              onClick={() => void handleSaveVideo(video)}
                            >
                              {saveBusyId === video.id ? (
                                <Loader2 className="size-3 animate-spin" />
                              ) : (
                                <Bookmark className="size-3" />
                              )}
                              Save
                            </Button>
                          )}
                          {referenceId ? (
                            <Button
                              asChild
                              size="sm"
                              variant="secondary"
                              className="h-7 gap-1.5"
                            >
                              <Link href="/references">
                                <Check className="size-3" />
                                In References
                              </Link>
                            </Button>
                          ) : (
                            <Button
                              size="sm"
                              variant="secondary"
                              className="h-7 gap-1.5"
                              disabled={referenceBusyId === video.id}
                              onClick={() => void handleUseAsReference(video)}
                            >
                              {referenceBusyId === video.id ? (
                                <Loader2 className="size-3 animate-spin" />
                              ) : (
                                <Link2 className="size-3" />
                              )}
                              Use as reference
                            </Button>
                          )}
                        </div>
                      </div>
                    </div>
                  </Card>
                );
              })}
            </div>
          )}
        </section>
      </div>

      <AlertDialog
        open={deleteTarget !== null}
        onOpenChange={(open) => {
          if (!open && !deletingId) setDeleteTarget(null);
        }}
      >
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>
              Remove “{deleteTarget ? creatorLabel(deleteTarget) : "creator"}”?
            </AlertDialogTitle>
            <AlertDialogDescription>
              This deletes the creator and all synced videos with their outlier
              scores. Saved outlier videos from this creator are removed too.
              References and content stay.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel disabled={deletingId !== null}>Cancel</AlertDialogCancel>
            <Button
              variant="destructive"
              className="h-8 gap-1.5"
              disabled={deletingId !== null}
              onClick={() => void confirmDeleteCreator()}
            >
              {deletingId && <Loader2 className="size-3.5 animate-spin" />}
              Delete creator
            </Button>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}
