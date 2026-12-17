"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { toast } from "sonner";
import {
  ArrowRight,
  Check,
  CircleAlert,
  Clapperboard,
  Download,
  Film,
  LayoutGrid,
  Loader2,
  Palette,
  Play,
  Plus,
  RefreshCw,
  RotateCcw,
  Save,
  Scissors,
  Sparkles,
  Trash2,
  Type,
  Wand2,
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
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { StyleMenu } from "@/components/content/style-menu";
import {
  createContent,
  deleteContent,
  getRenderState,
  listContent,
  matchContent,
  renderContent,
  retryRender,
  updateContent,
} from "@/lib/actions/content";
import type {
  BrandCaptionPreset,
  BrandKit,
  ContentItem,
  ContentMatches,
  ContentStatus,
  FeaturesHealth,
  FootageAsset,
  JobBrief,
  MatchSegment,
  ReferenceVideo,
  Render,
  RenderStatus,
  StyleSummary,
  TimelineDocument,
} from "@/lib/api/types";
import { cn } from "@/lib/utils";

const ROLE_LABELS: Record<string, string> = {
  hook: "Hook",
  context: "Context",
  problem: "Problem",
  proof: "Proof",
  insight: "Insight",
  story: "Story",
  cta: "Call to action",
  transition: "Transition",
  other: "Other",
};

const ROLE_BADGE: Record<string, string> = {
  hook: "border-amber-400/25 bg-amber-500/15 text-amber-200",
  context: "border-sky-400/25 bg-sky-500/15 text-sky-200",
  problem: "border-rose-400/25 bg-rose-500/15 text-rose-200",
  proof: "border-emerald-400/25 bg-emerald-500/15 text-emerald-200",
  insight: "border-indigo-400/25 bg-indigo-500/15 text-indigo-200",
  story: "border-violet-400/25 bg-violet-500/15 text-violet-200",
  cta: "border-teal-400/25 bg-teal-500/15 text-teal-200",
  transition: "border-zinc-400/25 bg-zinc-500/15 text-zinc-300",
  other: "border-white/10 bg-white/[0.04] text-zinc-300",
};

const ROLE_BAR: Record<string, string> = {
  hook: "bg-amber-400/75",
  context: "bg-sky-400/70",
  problem: "bg-rose-400/70",
  proof: "bg-emerald-400/70",
  insight: "bg-indigo-400/70",
  story: "bg-violet-400/70",
  cta: "bg-teal-400/70",
  transition: "bg-zinc-400/60",
  other: "bg-zinc-500/60",
};

interface ContentViewProps {
  projectId: string;
  projectName: string;
  analyzedReferences: ReferenceVideo[];
  initialItems: ContentItem[];
  total: number;
  initialSelected: ContentItem | null;
  initialRenders: Render[];
  features: FeaturesHealth | null;
  brandKits: BrandKit[];
  initialError: string | null;
  styles: StyleSummary[];
  stylesError: string | null;
  footage: FootageAsset[];
  initialStyleId?: string | null;
}

interface ClipDraft {
  start: number;
  end: number;
  volume: number;
  transitionType: "cut" | "fade";
  transitionDuration: number;
}

interface CaptionDraftRow {
  id: string;
  start: number;
  end: number;
  text: string;
}

interface CaptionStyleDraft {
  preset: BrandCaptionPreset;
  font_size: number;
  color: string;
  highlight_color: string;
  background: string;
  uppercase: boolean;
}

function clipDraftOf(clip: TimelineDocument["clips"][number]): ClipDraft {
  return {
    start: clip.source.source_start_seconds,
    end: clip.source.source_end_seconds,
    volume: clip.volume,
    transitionType: clip.transition_out?.type === "fade" ? "fade" : "cut",
    transitionDuration: clip.transition_out?.duration_seconds || 0.3,
  };
}

function captionRowsOf(timeline: TimelineDocument): CaptionDraftRow[] {
  return (timeline.captions?.segments ?? []).map((segment, index) => ({
    id: `cap-${index}-${segment.start_seconds}`,
    start: segment.start_seconds,
    end: segment.end_seconds,
    text: segment.text,
  }));
}

function styleDraftOf(timeline: TimelineDocument): CaptionStyleDraft | null {
  const style = timeline.captions?.style;
  if (!style) return null;
  return {
    preset: (style.preset as BrandCaptionPreset) ?? "bold_block",
    font_size: style.font_size ?? 64,
    color: style.color ?? "#FFFFFF",
    highlight_color: style.highlight_color ?? "#FFD400",
    background: style.background ?? "#000000",
    uppercase: style.uppercase ?? true,
  };
}

function roleKey(role: string | null | undefined): string {
  if (!role) return "other";
  return role in ROLE_LABELS ? role : "other";
}

function roleLabel(role: string | null | undefined): string {
  return ROLE_LABELS[roleKey(role)];
}

function formatClock(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined || !Number.isFinite(seconds)) return "—";
  const total = Math.max(0, Math.round(seconds));
  const minutes = Math.floor(total / 60);
  const rest = total % 60;
  return `${minutes}:${String(rest).padStart(2, "0")}`;
}

function formatOneDecimal(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined || !Number.isFinite(seconds)) return "—";
  return `${seconds.toFixed(1)} s`;
}

function formatBytes(bytes: number | null | undefined): string {
  if (bytes === null || bytes === undefined || !Number.isFinite(bytes)) return "—";
  if (bytes < 1024) return `${bytes} B`;
  const units = ["KB", "MB", "GB"];
  let value = bytes / 1024;
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit += 1;
  }
  return `${value >= 100 ? Math.round(value) : value.toFixed(1)} ${units[unit]}`;
}

function percent(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "—";
  return `${Math.round(Math.max(0, Math.min(1, value)) * 100)}%`;
}

function isJobActive(job: JobBrief | null | undefined): boolean {
  return job !== null && job !== undefined && (job.status === "queued" || job.status === "running");
}

function contentStatusMeta(status: ContentStatus): { label: string; className: string } {
  switch (status) {
    case "draft":
      return { label: "Draft", className: "border-amber-400/25 bg-amber-500/15 text-amber-200" };
    case "matching":
      return { label: "Matching…", className: "border-sky-400/25 bg-sky-500/20 text-sky-100" };
    case "ready_to_render":
      return {
        label: "Ready to render",
        className: "border-emerald-400/25 bg-emerald-500/15 text-emerald-200",
      };
    case "rendering":
      return { label: "Rendering…", className: "border-sky-400/25 bg-sky-500/20 text-sky-100" };
    case "review":
      return {
        label: "Review",
        className: "border-violet-400/25 bg-violet-500/20 text-violet-100",
      };
    case "approved":
      return {
        label: "Approved",
        className: "border-emerald-400/25 bg-emerald-500/15 text-emerald-200",
      };
    case "exported":
      return {
        label: "Exported",
        className: "border-teal-400/25 bg-teal-500/15 text-teal-200",
      };
    default:
      return { label: "Failed", className: "border-red-400/25 bg-red-500/20 text-red-200" };
  }
}

function renderStatusMeta(
  status: RenderStatus,
  progress: number,
): { label: string; className: string } {
  switch (status) {
    case "queued":
      return { label: "Queued", className: "border-zinc-400/25 bg-zinc-500/15 text-zinc-200" };
    case "processing":
      return {
        label: `Rendering ${progress}%`,
        className: "border-sky-400/25 bg-sky-500/20 text-sky-100",
      };
    case "ready":
      return {
        label: "Ready",
        className: "border-emerald-400/25 bg-emerald-500/15 text-emerald-200",
      };
    case "failed":
      return { label: "Failed", className: "border-red-400/25 bg-red-500/20 text-red-200" };
    default:
      return { label: "Canceled", className: "border-zinc-400/25 bg-zinc-500/15 text-zinc-300" };
  }
}

function timelineOf(item: ContentItem | null): TimelineDocument | null {
  if (!item) return null;
  const timeline = item.timeline as Partial<TimelineDocument>;
  if (!Array.isArray(timeline?.clips) || timeline.clips.length === 0) return null;
  return timeline as TimelineDocument;
}

function renderOptionNumber(render: Render, key: string): number | null {
  const value = render.render_options[key];
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function renderIsPreview(render: Render): boolean {
  return render.render_options.preview === true;
}

function itemThumbnailUrl(item: ContentItem): string | null {
  if (item.latest_render && item.latest_render.thumbnail_storage_key) {
    return `/api/renders/${item.latest_render.id}/thumbnail`;
  }
  if (item.reference_video_id) {
    return `/api/references/${item.reference_video_id}/thumbnail`;
  }
  return null;
}

function visibleCandidates(segment: MatchSegment) {
  return segment.candidates.filter(
    (candidate, index) =>
      index < 4 || candidate.candidate_id === segment.selected_candidate_id,
  );
}

function titleFor(reference: ReferenceVideo): string {
  return reference.title || `Reference ${reference.id.slice(0, 8)}`;
}

export function ContentView({
  projectId,
  projectName,
  analyzedReferences,
  initialItems,
  total,
  initialSelected,
  initialRenders,
  features,
  brandKits,
  initialError,
  styles,
  stylesError,
  footage,
  initialStyleId = null,
}: ContentViewProps) {
  const router = useRouter();
  const [items, setItems] = useState<ContentItem[]>(initialItems);
  const [selectedId, setSelectedId] = useState<string | null>(initialSelected?.id ?? null);
  const [detail, setDetail] = useState<ContentItem | null>(initialSelected);
  const [renders, setRenders] = useState<Render[]>(initialRenders);
  const [detailLoading, setDetailLoading] = useState(false);
  const [createRefId, setCreateRefId] = useState<string>(analyzedReferences[0]?.id ?? "");
  const [creating, setCreating] = useState(false);
  const [matching, setMatching] = useState(false);
  const [renderingMode, setRenderingMode] = useState<"preview" | "final" | null>(null);
  const [savingSegment, setSavingSegment] = useState<number | null>(null);
  const [renaming, setRenaming] = useState(false);
  const [titleDraft, setTitleDraft] = useState<string | null>(null);
  const [retryingRenderId, setRetryingRenderId] = useState<string | null>(null);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [previewRender, setPreviewRender] = useState<Render | null>(null);
  const [studioBusy, setStudioBusy] = useState<string | null>(null);
  const [studioBrandOverride, setStudioBrandOverride] = useState<string | null>(null);
  const [clipDrafts, setClipDrafts] = useState<Record<string, ClipDraft>>({});
  const [captionDrafts, setCaptionDrafts] = useState<CaptionDraftRow[] | null>(null);
  const [styleDraft, setStyleDraft] = useState<CaptionStyleDraft | null>(null);

  const timeline = timelineOf(detail);
  const matches: ContentMatches | null = detail?.matches ?? null;
  const activeRender = renders.find(
    (render) => render.status === "queued" || render.status === "processing",
  );
  const polling =
    (detail !== null &&
      (detail.status === "matching" ||
        detail.status === "rendering" ||
        isJobActive(detail.job))) ||
    activeRender !== undefined ||
    items.some(
      (item) =>
        item.status === "matching" ||
        item.status === "rendering" ||
        isJobActive(item.job),
    );

  const brandSelectValue = studioBrandOverride ?? detail?.brand_kit_id ?? "";
  const visibleCaptions = captionDrafts ?? (timeline ? captionRowsOf(timeline) : []);
  const visibleStyle = styleDraft ?? (timeline ? styleDraftOf(timeline) : null);
  const styleForm: CaptionStyleDraft = visibleStyle ?? {
    preset: "bold_block",
    font_size: 64,
    color: "#FFFFFF",
    highlight_color: "#FFD400",
    background: "#000000",
    uppercase: true,
  };

  function resetStudioDrafts() {
    setStudioBrandOverride(null);
    setClipDrafts({});
    setCaptionDrafts(null);
    setStyleDraft(null);
  }

  const refreshSelected = useCallback(async () => {
    const listPromise = listContent(projectId);
    if (selectedId) {
      const state = await getRenderState(selectedId);
      if (state.ok) {
        setDetail(state.data.content);
        setRenders(state.data.renders.items);
      }
    }
    const list = await listPromise;
    if (list.ok) {
      setItems(list.data.items);
    }
  }, [selectedId, projectId]);

  useEffect(() => {
    if (!polling) return;
    const timer = window.setInterval(() => {
      void refreshSelected();
    }, 2500);
    return () => window.clearInterval(timer);
  }, [polling, refreshSelected]);

  async function selectItem(id: string) {
    if (id === selectedId && detail) return;
    resetStudioDrafts();
    setSelectedId(id);
    setDetail(null);
    setRenders([]);
    setTitleDraft(null);
    setDetailLoading(true);
    const state = await getRenderState(id);
    setDetailLoading(false);
    if (!state.ok) {
      toast.error(state.error);
      return;
    }
    setDetail(state.data.content);
    setRenders(state.data.renders.items);
  }

  async function handleCreate() {
    const reference =
      analyzedReferences.find((item) => item.id === createRefId) ?? analyzedReferences[0];
    if (!reference) {
      toast.error("Analyze a reference video first.");
      return;
    }
    setCreating(true);
    const result = await createContent({ projectId, referenceVideoId: reference.id });
    setCreating(false);
    if (!result.ok) {
      toast.error(result.error);
      return;
    }
    const item = result.data;
    resetStudioDrafts();
    setItems((previous) => [item, ...previous.filter((entry) => entry.id !== item.id)]);
    setSelectedId(item.id);
    setDetail(item);
    setRenders([]);
    setTitleDraft(null);
    toast.success("Content draft created.");
    router.refresh();
  }

  async function handleMatch() {
    if (!detail) return;
    setMatching(true);
    const result = await matchContent(detail.id);
    setMatching(false);
    if (!result.ok) {
      toast.error(result.error);
      return;
    }
    const job = result.data.job;
    setDetail((previous) =>
      previous
        ? {
            ...previous,
            status: "matching",
            error: null,
            job: {
              id: job.id,
              kind: job.kind,
              status: job.status,
              progress: job.progress,
              error: job.error,
            },
          }
        : previous,
    );
    setItems((previous) =>
      previous.map((entry) =>
        entry.id === detail.id ? { ...entry, status: "matching", error: null } : entry,
      ),
    );
    toast.success("Finding footage for each shot.");
  }

  async function handleUseCandidate(segmentIndex: number, candidateId: string) {
    if (!detail) return;
    setSavingSegment(segmentIndex);
    const result = await updateContent(detail.id, {
      selections: [{ segmentIndex, candidateId }],
    });
    setSavingSegment(null);
    if (!result.ok) {
      toast.error(result.error);
      return;
    }
    resetStudioDrafts();
    setDetail(result.data);
    setItems((previous) =>
      previous.map((entry) => (entry.id === result.data.id ? result.data : entry)),
    );
    toast.success("Timeline updated.");
  }

  async function handleRename() {
    if (!detail || renaming) return;
    const nextTitle = (titleDraft ?? detail.title).trim();
    if (!nextTitle) {
      toast.error("Enter a title.");
      return;
    }
    if (nextTitle === detail.title) {
      setTitleDraft(null);
      return;
    }
    setRenaming(true);
    const result = await updateContent(detail.id, { title: nextTitle });
    setRenaming(false);
    if (!result.ok) {
      toast.error(result.error);
      return;
    }
    setDetail(result.data);
    setTitleDraft(null);
    setItems((previous) =>
      previous.map((entry) => (entry.id === result.data.id ? result.data : entry)),
    );
    toast.success("Title saved.");
    router.refresh();
  }

  async function handleRender(preview: boolean) {
    if (!detail) return;
    setRenderingMode(preview ? "preview" : "final");
    const result = await renderContent(detail.id, preview);
    setRenderingMode(null);
    if (!result.ok) {
      toast.error(result.error);
      return;
    }
    setRenders((previous) => [
      result.data.render,
      ...previous.filter((entry) => entry.id !== result.data.render.id),
    ]);
    setDetail((previous) =>
      previous ? { ...previous, status: "rendering", error: null } : previous,
    );
    setItems((previous) =>
      previous.map((entry) =>
        entry.id === detail.id ? { ...entry, status: "rendering", error: null } : entry,
      ),
    );
    toast.success(preview ? "Preview render queued." : "Final render queued.");
  }

  async function handleRetryRender(renderId: string) {
    setRetryingRenderId(renderId);
    const result = await retryRender(renderId);
    setRetryingRenderId(null);
    if (!result.ok) {
      toast.error(result.error);
      return;
    }
    setRenders((previous) =>
      previous.map((entry) =>
        entry.id === result.data.render.id ? result.data.render : entry,
      ),
    );
    if (detail) {
      setDetail({ ...detail, status: "rendering", error: null });
    }
    toast.success("Render queued again.");
  }

  async function confirmDelete() {
    if (!detail || deleting) return;
    setDeleting(true);
    const targetId = detail.id;
    const result = await deleteContent(targetId);
    setDeleting(false);
    if (!result.ok) {
      toast.error(result.error);
      return;
    }
    setDeleteOpen(false);
    setPreviewRender(null);
    resetStudioDrafts();
    const remaining = items.filter((entry) => entry.id !== targetId);
    setItems(remaining);
    toast.success("Content deleted.");
    router.refresh();
    if (remaining.length > 0) {
      const nextId = remaining[0].id;
      setSelectedId(nextId);
      setDetail(null);
      setRenders([]);
      setTitleDraft(null);
      setDetailLoading(true);
      const state = await getRenderState(nextId);
      setDetailLoading(false);
      if (state.ok) {
        setDetail(state.data.content);
        setRenders(state.data.renders.items);
      }
    } else {
      setSelectedId(null);
      setDetail(null);
      setRenders([]);
      setTitleDraft(null);
    }
  }

  function updateClipDraft(clipId: string, patch: Partial<ClipDraft>, fallback: ClipDraft) {
    setClipDrafts((previous) => ({
      ...previous,
      [clipId]: { ...(previous[clipId] ?? fallback), ...patch },
    }));
  }

  function updateCaptionDraft(id: string, patch: Partial<CaptionDraftRow>) {
    setCaptionDrafts((previous) =>
      (previous ?? visibleCaptions).map((row) =>
        row.id === id ? { ...row, ...patch } : row,
      ),
    );
  }

  function addCaptionDraft() {
    if (!timeline) return;
    const current = captionDrafts ?? captionRowsOf(timeline);
    const duration = timeline.duration_seconds;
    const start = Math.min(
      Math.max(0, Math.round((current[current.length - 1]?.end ?? 0) * 10) / 10),
      Math.max(0, duration - 0.5),
    );
    const end = Math.min(duration, Math.round((start + 1.5) * 10) / 10);
    setCaptionDrafts([
      ...current,
      {
        id: `new-${Date.now()}`,
        start: start,
        end: end > start ? end : Math.min(duration, start + 0.5),
        text: "New caption",
      },
    ]);
  }

  async function applyContentUpdate(
    key: string,
    input: Parameters<typeof updateContent>[1],
    successMessage: string,
  ): Promise<boolean> {
    if (!detail) return false;
    setStudioBusy(key);
    const result = await updateContent(detail.id, input);
    setStudioBusy(null);
    if (!result.ok) {
      toast.error(result.error);
      return false;
    }
    setDetail(result.data);
    setItems((previous) =>
      previous.map((entry) => (entry.id === result.data.id ? result.data : entry)),
    );
    toast.success(successMessage);
    return true;
  }

  async function handleApplyBrandKit() {
    const saved = await applyContentUpdate(
      "brand",
      { brandKitId: brandSelectValue || null },
      brandSelectValue ? "Brand kit applied." : "Brand kit removed.",
    );
    if (saved) {
      setStudioBrandOverride(null);
      setClipDrafts({});
    }
  }

  async function handleSaveClip(clipId: string) {
    const clip = timeline?.clips.find((item) => item.id === clipId);
    if (!clip) return;
    const draft = clipDrafts[clipId] ?? clipDraftOf(clip);
    if (draft.end - draft.start < 0.05) {
      toast.error("Clip end must be after clip start.");
      return;
    }
    const saved = await applyContentUpdate(
      `clip:${clipId}`,
      {
        timelineEdits: {
          clipEdits: [
            {
              clipId,
              sourceStartSeconds: draft.start,
              sourceEndSeconds: draft.end,
              volume: draft.volume,
              transitionOut: {
                type: draft.transitionType,
                durationSeconds:
                  draft.transitionType === "fade" ? draft.transitionDuration : 0,
              },
            },
          ],
        },
      },
      "Clip updated.",
    );
    if (saved) {
      setClipDrafts((previous) => {
        const next = { ...previous };
        delete next[clipId];
        return next;
      });
    }
  }

  async function handleSaveCaptions() {
    const rows = captionDrafts ?? visibleCaptions;
    if (rows.some((row) => row.end <= row.start)) {
      toast.error("Caption end must be after start.");
      return;
    }
    if (rows.some((row) => !row.text.trim())) {
      toast.error("Caption text is required.");
      return;
    }
    const saved = await applyContentUpdate(
      "captions",
      {
        timelineEdits: {
          captions: rows.map((row) => ({
            startSeconds: row.start,
            endSeconds: row.end,
            text: row.text,
          })),
        },
      },
      rows.length === 0 ? "Captions cleared." : "Captions saved.",
    );
    if (saved) setCaptionDrafts(null);
  }

  async function handleSaveCaptionStyle() {
    if (!visibleStyle) return;
    const saved = await applyContentUpdate(
      "style",
      {
        timelineEdits: {
          captionStyle: {
            preset: visibleStyle.preset,
            fontSize: visibleStyle.font_size,
            color: visibleStyle.color,
            highlightColor: visibleStyle.highlight_color,
            background: visibleStyle.background,
            uppercase: visibleStyle.uppercase,
          },
        },
      },
      "Caption style saved.",
    );
    if (saved) setStyleDraft(null);
  }

  const storageReady = features ? features.storage.status === "configured" : true;
  const embeddingsReady = features ? features.embeddings.status === "configured" : true;
  const creatingBusy = creating;

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="flex items-start gap-3">
          <div className="grid size-10 shrink-0 place-items-center rounded-xl border border-violet-400/20 bg-violet-500/10 text-violet-300">
            <LayoutGrid className="size-5" />
          </div>
          <div className="min-w-0">
            <h1 className="text-2xl font-semibold tracking-tight text-zinc-50">Content</h1>
            <p className="mt-1 max-w-2xl text-sm leading-relaxed text-muted-foreground">
              Choose a style for a video, or build an edit from an analyzed
              reference below. The reference studio matches clips to each
              blueprint shot, builds a timeline and renders it with FFmpeg.
            </p>
            <p className="mt-1 text-xs text-muted-foreground/80">
              Project · {projectName} · {total} {total === 1 ? "content item" : "content items"}
            </p>
          </div>
        </div>
      </div>

      <StyleMenu
        projectId={projectId}
        styles={styles}
        stylesError={stylesError}
        footage={footage}
        initialStyleId={initialStyleId}
      />

      <div className="flex flex-wrap items-end justify-between gap-2 pt-1">
        <div>
          <h2 className="text-sm font-medium text-zinc-100">Reference studio</h2>
          <p className="mt-0.5 text-xs text-muted-foreground">
            Turn an analyzed reference into a draft with your own footage.
          </p>
        </div>
      </div>

      {!storageReady && features && (
        <div className="flex items-start gap-3 rounded-xl border border-red-400/20 bg-red-500/[0.07] px-4 py-3 text-sm">
          <CircleAlert className="mt-0.5 size-4 shrink-0 text-red-300" />
          <div className="space-y-1">
            <p className="font-medium text-red-100">File storage is not configured</p>
            <p className="text-xs leading-relaxed text-red-200/80">
              {features.storage.detail ||
                "Add SUPABASE_URL, SUPABASE_SECRET_KEY and SUPABASE_STORAGE_BUCKET to the backend environment to match and render."}
            </p>
          </div>
        </div>
      )}

      {!embeddingsReady && features && (
        <div className="flex items-start gap-3 rounded-xl border border-amber-400/20 bg-amber-500/[0.06] px-4 py-3 text-sm">
          <CircleAlert className="mt-0.5 size-4 shrink-0 text-amber-300" />
          <div className="space-y-1">
            <p className="font-medium text-amber-100">Footage matching needs embeddings</p>
            <p className="text-xs leading-relaxed text-amber-200/80">
              {features.embeddings.detail ||
                "Set EMBEDDINGS_ENABLED=true in backend/.env and restart the backend to turn on matching."}
            </p>
          </div>
        </div>
      )}

      {initialError && (
        <div className="flex items-start gap-3 rounded-xl border border-red-400/20 bg-red-500/[0.07] px-4 py-3 text-sm">
          <CircleAlert className="mt-0.5 size-4 shrink-0 text-red-300" />
          <div className="space-y-1">
            <p className="font-medium text-red-100">Could not load content items</p>
            <p className="text-xs leading-relaxed text-red-200/80">{initialError}</p>
          </div>
        </div>
      )}

      <div className="grid gap-5 lg:grid-cols-[minmax(0,330px)_minmax(0,1fr)]">
        <aside className="min-w-0 space-y-4">
          <Card className="gap-0 border-white/[0.07] bg-card/60 p-4">
            <div className="flex items-start gap-3">
              <div className="grid size-9 shrink-0 place-items-center rounded-xl border border-white/[0.08] bg-white/[0.03] text-violet-300">
                <Sparkles className="size-4" />
              </div>
              <div className="min-w-0 flex-1">
                <h2 className="text-sm font-medium text-zinc-100">Create from a reference</h2>
                <p className="mt-1 text-xs leading-relaxed text-muted-foreground">
                  Pick a reference with an analyzed blueprint. The new draft starts empty.
                </p>
              </div>
            </div>

            {analyzedReferences.length === 0 ? (
              <div className="mt-3 space-y-2 rounded-lg border border-dashed border-white/[0.1] bg-white/[0.02] p-3">
                <p className="text-xs leading-relaxed text-muted-foreground">
                  No analyzed reference videos in this project yet.
                </p>
                <Button
                  asChild
                  size="sm"
                  variant="secondary"
                  className="h-7 gap-1.5"
                >
                  <Link href="/references">
                    Go to References
                    <ArrowRight className="size-3.5" />
                  </Link>
                </Button>
              </div>
            ) : (
              <>
                <div className="mt-3 space-y-1.5">
                  {analyzedReferences.map((reference) => {
                    const active = reference.id === (createRefId || analyzedReferences[0].id);
                    return (
                      <button
                        key={reference.id}
                        type="button"
                        onClick={() => setCreateRefId(reference.id)}
                        aria-pressed={active}
                        className={cn(
                          "flex w-full cursor-pointer items-center gap-2.5 rounded-lg border p-2 text-left transition-colors",
                          active
                            ? "border-violet-400/35 bg-violet-500/[0.08]"
                            : "border-white/[0.07] bg-white/[0.02] hover:border-white/[0.14]",
                        )}
                      >
                        <span className="block h-10 w-7 shrink-0 overflow-hidden rounded bg-black/40">
                          {reference.thumbnail_storage_key ? (
                            // eslint-disable-next-line @next/next/no-img-element -- authenticated thumbnail route
                            <img
                              src={`/api/references/${reference.id}/thumbnail`}
                              alt=""
                              className="h-full w-full object-cover"
                              loading="lazy"
                            />
                          ) : (
                            <span className="flex h-full w-full items-center justify-center">
                              <Clapperboard className="size-3.5 text-zinc-700" />
                            </span>
                          )}
                        </span>
                        <span className="min-w-0 flex-1">
                          <span className="block truncate text-xs font-medium text-zinc-100">
                            {titleFor(reference)}
                          </span>
                          <span className="mt-0.5 block text-[11px] text-muted-foreground">
                            {formatClock(reference.duration_seconds)} · blueprint v
                            {reference.latest_blueprint?.version ?? 1}
                          </span>
                        </span>
                        {active && <Check className="size-3.5 shrink-0 text-violet-300" />}
                      </button>
                    );
                  })}
                </div>
                <Button
                  className="mt-3 h-8 w-full gap-1.5 bg-zinc-50 text-zinc-950 hover:bg-zinc-200"
                  disabled={creatingBusy}
                  onClick={() => void handleCreate()}
                >
                  {creating ? (
                    <Loader2 className="size-3.5 animate-spin" />
                  ) : (
                    <Plus className="size-3.5" />
                  )}
                  Create draft
                </Button>
              </>
            )}
          </Card>

          <div>
            <div className="mb-2 flex items-center justify-between px-1">
              <p className="text-[11px] font-semibold uppercase tracking-[0.16em] text-zinc-500">
                Content items
              </p>
              <span className="text-[11px] text-muted-foreground">{items.length}</span>
            </div>
            {items.length === 0 ? (
              <div className="rounded-xl border border-dashed border-white/[0.1] bg-white/[0.02] px-3 py-5 text-center text-xs leading-relaxed text-muted-foreground">
                No content drafts yet. Create one from an analyzed reference above.
              </div>
            ) : (
              <div className="space-y-2">
                {items.map((item) => {
                  const selected = item.id === selectedId;
                  const status = contentStatusMeta(item.status);
                  const thumb = itemThumbnailUrl(item);
                  const itemTimeline = timelineOf(item);
                  const itemMatches = item.matches;
                  return (
                    <Card
                      key={item.id}
                      className={cn(
                        "gap-0 border p-3 transition-colors",
                        selected
                          ? "border-violet-400/30 bg-violet-500/[0.06]"
                          : "border-white/[0.07] bg-card/60 hover:border-white/[0.14]",
                      )}
                    >
                      <button
                        type="button"
                        onClick={() => void selectItem(item.id)}
                        aria-pressed={selected}
                        className="flex w-full cursor-pointer items-start gap-3 text-left"
                      >
                        <span className="relative block h-12 w-9 shrink-0 overflow-hidden rounded bg-black/40">
                          {thumb ? (
                            // eslint-disable-next-line @next/next/no-img-element -- authenticated media route
                            <img
                              src={thumb}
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
                            {item.title}
                          </span>
                          <span className="mt-0.5 block truncate text-[11px] text-muted-foreground">
                            {itemTimeline
                              ? `${formatClock(itemTimeline.duration_seconds)} · ${itemTimeline.clips.length} shots`
                              : "No timeline yet"}
                            {itemMatches && itemMatches.missing_count > 0
                              ? ` · ${itemMatches.missing_count} missing`
                              : ""}
                          </span>
                          <span className="mt-1.5 inline-flex">
                            <Badge className={cn("border text-[10px]", status.className)}>
                              {status.label}
                            </Badge>
                          </span>
                        </span>
                      </button>
                    </Card>
                  );
                })}
              </div>
            )}
          </div>
        </aside>

        <section className="min-w-0 space-y-4">
          {detailLoading && (
            <Card className="flex items-center gap-2 border-white/[0.07] bg-card/60 p-5 text-sm text-muted-foreground">
              <Loader2 className="size-4 animate-spin" />
              Loading content item…
            </Card>
          )}

          {!detailLoading && !detail && (
            <div className="relative overflow-hidden rounded-2xl border border-dashed border-white/[0.1] bg-card/50 px-6 py-16 text-center">
              <div className="mx-auto flex max-w-md flex-col items-center gap-3">
                <div className="grid size-12 place-items-center rounded-2xl border border-white/[0.08] bg-white/[0.03] text-violet-300">
                  <Wand2 className="size-5" />
                </div>
                <div className="space-y-1.5">
                  <h2 className="text-base font-medium text-zinc-100">No content selected</h2>
                  <p className="text-sm leading-relaxed text-muted-foreground">
                    Create a draft from an analyzed reference. Then match footage,
                    pick clips for each shot and render the edit.
                  </p>
                </div>
              </div>
            </div>
          )}

          {detail && (
            <>
              <Card className="gap-0 border-white/[0.07] bg-card/60 p-4">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <Badge
                        className={cn(
                          "border text-[11px]",
                          contentStatusMeta(detail.status).className,
                        )}
                      >
                        {contentStatusMeta(detail.status).label}
                      </Badge>
                      {timeline && (
                        <>
                          <Badge className="border border-white/10 bg-white/[0.04] text-[11px] text-zinc-300">
                            {timeline.canvas.width} × {timeline.canvas.height}
                          </Badge>
                          <Badge className="border border-white/[0.08] bg-white/[0.03] text-[11px] text-zinc-400">
                            {timeline.canvas.aspect_ratio}
                          </Badge>
                        </>
                      )}
                    </div>
                    <div className="mt-2.5 flex flex-wrap items-center gap-2">
                      <Input
                        aria-label="Content title"
                        value={titleDraft ?? detail.title}
                        onChange={(event) => setTitleDraft(event.target.value)}
                        className="h-8 min-w-0 flex-1 basis-48 border-white/[0.08] bg-white/[0.03] text-sm"
                      />
                      <Button
                        size="sm"
                        variant="secondary"
                        className="h-8 gap-1.5"
                        disabled={
                          renaming ||
                          (titleDraft !== null && titleDraft.trim() === detail.title)
                        }
                        onClick={() => void handleRename()}
                      >
                        {renaming ? (
                          <Loader2 className="size-3.5 animate-spin" />
                        ) : (
                          <Save className="size-3.5" />
                        )}
                        Save
                      </Button>
                    </div>
                  </div>
                  <Button
                    size="icon"
                    variant="ghost"
                    aria-label="Delete content"
                    className="size-8 shrink-0 text-zinc-400 hover:bg-red-500/10 hover:text-red-300"
                    disabled={detail.status === "matching" || detail.status === "rendering"}
                    onClick={() => setDeleteOpen(true)}
                  >
                    <Trash2 className="size-4" />
                  </Button>
                </div>

                <div className="mt-3 flex flex-wrap items-center gap-2">
                  <Button
                    size="sm"
                    variant="secondary"
                    className="h-8 gap-1.5"
                    disabled={
                      matching ||
                      detail.status === "matching" ||
                      detail.status === "rendering"
                    }
                    onClick={() => void handleMatch()}
                  >
                    {matching || detail.status === "matching" ? (
                      <Loader2 className="size-3.5 animate-spin" />
                    ) : (
                      <RefreshCw className="size-3.5" />
                    )}
                    {detail.status === "matching" ? "Matching…" : matches ? "Match again" : "Match footage"}
                  </Button>
                  <Button
                    size="sm"
                    className="h-8 gap-1.5 bg-zinc-50 text-zinc-950 hover:bg-zinc-200"
                    disabled={
                      !timeline ||
                      renderingMode !== null ||
                      detail.status === "matching" ||
                      detail.status === "rendering"
                    }
                    onClick={() => void handleRender(true)}
                  >
                    {renderingMode === "preview" ? (
                      <Loader2 className="size-3.5 animate-spin" />
                    ) : (
                      <Play className="size-3.5" />
                    )}
                    Render preview
                  </Button>
                  <Button
                    size="sm"
                    variant="secondary"
                    className="h-8 gap-1.5"
                    disabled={
                      !timeline ||
                      renderingMode !== null ||
                      detail.status === "matching" ||
                      detail.status === "rendering"
                    }
                    onClick={() => void handleRender(false)}
                  >
                    {renderingMode === "final" ? (
                      <Loader2 className="size-3.5 animate-spin" />
                    ) : (
                      <Film className="size-3.5" />
                    )}
                    Render final
                  </Button>
                </div>

                {detail.status === "matching" && (
                  <div className="mt-3 flex items-center gap-2 rounded-lg border border-sky-400/20 bg-sky-500/[0.07] px-3 py-2 text-xs text-sky-100">
                    <Loader2 className="size-3.5 animate-spin" />
                    Finding and ranking footage for each shot
                    {detail.job ? ` · ${detail.job.progress}%` : "…"}
                  </div>
                )}
                {detail.status === "rendering" && (
                  <div className="mt-3 space-y-1.5 rounded-lg border border-sky-400/20 bg-sky-500/[0.07] px-3 py-2 text-xs text-sky-100">
                    <div className="flex items-center gap-2">
                      <Loader2 className="size-3.5 animate-spin" />
                      Rendering video with FFmpeg
                      {activeRender ? ` · ${activeRender.progress}%` : "…"}
                    </div>
                    {activeRender && (
                      <div className="h-1 overflow-hidden rounded-full bg-white/10">
                        <div
                          className="h-full rounded-full bg-sky-400 transition-all"
                          style={{ width: `${Math.max(4, activeRender.progress)}%` }}
                        />
                      </div>
                    )}
                  </div>
                )}
                {detail.error && (
                  <div className="mt-3 flex items-start gap-2 rounded-lg border border-red-400/20 bg-red-500/[0.07] px-3 py-2 text-xs text-red-200">
                    <CircleAlert className="mt-0.5 size-3.5 shrink-0" />
                    <span className="break-words">{detail.error}</span>
                  </div>
                )}
              </Card>

              {!matches && !timeline && (
                <Card className="border-dashed border-white/[0.12] bg-card/40 px-5 py-8 text-center">
                  <div className="mx-auto flex max-w-md flex-col items-center gap-2.5">
                    <div className="grid size-10 place-items-center rounded-xl border border-white/[0.08] bg-white/[0.03] text-violet-300">
                      <Wand2 className="size-4" />
                    </div>
                    <h2 className="text-sm font-medium text-zinc-100">
                      No matches yet
                    </h2>
                    <p className="text-xs leading-relaxed text-muted-foreground">
                      Click <span className="text-zinc-200">Match footage</span> to
                      search this project&apos;s footage for every blueprint shot.
                      Each shot uses its semantic query and a reference frame, with
                      filters for orientation and minimum length.
                    </p>
                  </div>
                </Card>
              )}

              {matches && (
                <Card className="gap-0 border-white/[0.07] bg-card/60 p-4">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <p className="text-[10px] font-semibold uppercase tracking-[0.18em] text-violet-300/80">
                        Timeline
                      </p>
                      <h2 className="mt-0.5 text-base font-semibold tracking-tight text-zinc-50">
                        {matches.matched_count} of {matches.segments.length} shots matched
                      </h2>
                    </div>
                    {matches.missing_count > 0 ? (
                      <Badge className="border border-amber-400/25 bg-amber-500/15 text-[11px] text-amber-200">
                        {matches.missing_count} missing
                      </Badge>
                    ) : (
                      <Badge className="border border-emerald-400/25 bg-emerald-500/15 text-[11px] text-emerald-200">
                        All shots matched
                      </Badge>
                    )}
                  </div>

                  <div className="mt-3 grid gap-2 sm:grid-cols-3">
                    <div className="rounded-lg border border-white/[0.06] bg-white/[0.02] px-3 py-2">
                      <p className="text-[10px] font-semibold uppercase tracking-[0.14em] text-zinc-500">
                        Duration
                      </p>
                      <p className="mt-0.5 text-sm font-medium text-zinc-100">
                        {timeline ? formatClock(timeline.duration_seconds) : "—"}
                      </p>
                    </div>
                    <div className="rounded-lg border border-white/[0.06] bg-white/[0.02] px-3 py-2">
                      <p className="text-[10px] font-semibold uppercase tracking-[0.14em] text-zinc-500">
                        Output
                      </p>
                      <p className="mt-0.5 text-sm font-medium text-zinc-100">
                        {timeline
                          ? `${timeline.canvas.width} × ${timeline.canvas.height} · ${timeline.canvas.fps} fps`
                          : "—"}
                      </p>
                    </div>
                    <div className="rounded-lg border border-white/[0.06] bg-white/[0.02] px-3 py-2">
                      <p className="text-[10px] font-semibold uppercase tracking-[0.14em] text-zinc-500">
                        Clips
                      </p>
                      <p className="mt-0.5 text-sm font-medium text-zinc-100">
                        {timeline ? timeline.clips.length : 0} in timeline
                      </p>
                    </div>
                  </div>

                  <div className="mt-3 flex h-10 w-full min-w-0 overflow-hidden rounded-lg border border-white/[0.06] bg-black/30">
                    {matches.segments.map((segment) => {
                      const selected = segment.candidates.find(
                        (candidate) => candidate.candidate_id === segment.selected_candidate_id,
                      );
                      const key = roleKey(segment.role);
                      return (
                        <div
                          key={segment.segment_index}
                          title={`Shot ${segment.segment_index + 1} · ${roleLabel(segment.role)} · ${formatOneDecimal(selected ? selected.source_end_seconds - selected.source_start_seconds : segment.duration_seconds)}`}
                          style={{
                            flexGrow: Math.max(0.1, segment.duration_seconds),
                            flexBasis: 0,
                          }}
                          className={cn(
                            "flex min-w-0 items-center justify-center gap-1 border-r border-black/30 px-1 text-[10px] font-medium text-zinc-950 last:border-r-0",
                            selected
                              ? ROLE_BAR[key]
                              : "bg-amber-500/15 text-amber-200",
                          )}
                        >
                          {selected ? (
                            <span className="truncate">
                              {segment.segment_index + 1} · {roleLabel(segment.role)}
                            </span>
                          ) : (
                            <span className="truncate">Missing</span>
                          )}
                        </div>
                      );
                    })}
                  </div>
                  <p className="mt-2 text-[11px] leading-relaxed text-muted-foreground">
                    Renders use the cuts, pacing, aspect fit, clip audio, captions, fade
                    transitions and the Brand Kit logo, watermark and intro/outro when
                    applied. Zoom stays in the timeline for later refinement.
                  </p>
                  {matches.notes.length > 0 && (
                    <ul className="mt-2 space-y-1 text-[11px] text-amber-200/80">
                      {matches.notes.map((note, index) => (
                        <li key={index}>• {note}</li>
                      ))}
                    </ul>
                  )}
                </Card>
              )}

              {timeline && (
                <Card className="gap-0 border-white/[0.07] bg-card/60 p-4">
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div>
                      <p className="text-[10px] font-semibold uppercase tracking-[0.18em] text-violet-300/80">
                        Production Studio
                      </p>
                      <h2 className="mt-0.5 text-base font-semibold tracking-tight text-zinc-50">
                        Edit clips, captions and brand styling
                      </h2>
                      <p className="mt-1 text-[11px] leading-relaxed text-muted-foreground">
                        Changes stay in the timeline. Render preview to check them, then
                        render final.
                      </p>
                    </div>
                    <div className="flex flex-wrap items-center gap-1.5">
                      {(timeline.brand?.applied ?? []).length > 0 &&
                        timeline.brand.applied.map((tag) => (
                          <Badge
                            key={tag}
                            className="border border-violet-400/25 bg-violet-500/15 text-[10px] text-violet-200"
                          >
                            {tag}
                          </Badge>
                        ))}
                    </div>
                  </div>

                  <div className="mt-3 rounded-lg border border-white/[0.06] bg-white/[0.02] p-3">
                    <div className="flex flex-wrap items-end gap-2">
                      <label className="min-w-[200px] flex-1 space-y-1">
                        <span className="flex items-center gap-1.5 text-[11px] font-medium uppercase tracking-[0.12em] text-zinc-500">
                          <Palette className="size-3.5" /> Brand kit
                        </span>
                        <select
                          aria-label="Brand kit for this content"
                          value={brandSelectValue}
                          onChange={(event) => setStudioBrandOverride(event.target.value)}
                          disabled={studioBusy !== null}
                          className="h-8 w-full rounded-lg border border-white/[0.08] bg-[#141414] px-2 text-xs text-zinc-100 outline-none focus:border-violet-400/40"
                        >
                          <option value="">No brand kit</option>
                          {brandKits.map((kit) => (
                            <option key={kit.id} value={kit.id}>
                              {kit.name}
                              {kit.is_default ? " (default)" : ""}
                            </option>
                          ))}
                        </select>
                      </label>
                      <Button
                        size="sm"
                        variant="secondary"
                        className="h-8 gap-1.5"
                        disabled={studioBusy !== null}
                        onClick={() => void handleApplyBrandKit()}
                      >
                        {studioBusy === "brand" ? (
                          <Loader2 className="size-3.5 animate-spin" />
                        ) : (
                          <Palette className="size-3.5" />
                        )}
                        Apply brand kit
                      </Button>
                      <Button
                        asChild
                        size="sm"
                        variant="ghost"
                        className="h-8 gap-1 text-zinc-300"
                      >
                        <Link href="/brand-kit">Edit kits</Link>
                      </Button>
                    </div>
                    <p className="mt-1.5 text-[10px] leading-relaxed text-muted-foreground">
                      Applying a kit sets the canvas format, caption style, default
                      transition, logo/watermark overlays and intro/outro. Choose “No brand
                      kit” and apply to remove them.
                    </p>
                  </div>

                  <div className="mt-3 space-y-2">
                    <p className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-[0.14em] text-zinc-500">
                      <Scissors className="size-3.5" /> Clips · trims, audio and transitions
                    </p>
                    {timeline.clips.map((clip, index) => {
                      const fallback = clipDraftOf(clip);
                      const draft = clipDrafts[clip.id] ?? fallback;
                      const busyKey = `clip:${clip.id}`;
                      const disabled =
                        studioBusy !== null ||
                        detail.status === "matching" ||
                        detail.status === "rendering";
                      return (
                        <div
                          key={clip.id}
                          className="rounded-lg border border-white/[0.06] bg-white/[0.02] p-3"
                        >
                          <div className="flex flex-wrap items-center gap-2">
                            <span className="grid size-5 place-items-center rounded border border-white/[0.08] bg-white/[0.03] text-[10px] font-medium text-zinc-300">
                              {index + 1}
                            </span>
                            <span className="text-xs font-medium text-zinc-100">
                              Clip {index + 1}
                            </span>
                            <span className="text-[11px] text-muted-foreground">
                              {formatOneDecimal(draft.end - draft.start)} long · starts at{" "}
                              {formatOneDecimal(clip.timeline_start_seconds)}
                            </span>
                          </div>
                          <div className="mt-2 grid gap-2 sm:grid-cols-2 lg:grid-cols-5">
                            <label className="space-y-1">
                              <span className="block text-[10px] uppercase tracking-[0.1em] text-zinc-500">
                                Source start
                              </span>
                              <Input
                                type="number"
                                min={0}
                                step={0.1}
                                aria-label={`Clip ${index + 1} source start`}
                                value={draft.start}
                                disabled={disabled}
                                onChange={(event) =>
                                  updateClipDraft(
                                    clip.id,
                                    { start: Math.max(0, Number(event.target.value) || 0) },
                                    fallback,
                                  )
                                }
                                className="h-8 border-white/[0.08] bg-white/[0.03] text-xs"
                              />
                            </label>
                            <label className="space-y-1">
                              <span className="block text-[10px] uppercase tracking-[0.1em] text-zinc-500">
                                Source end (s)
                              </span>
                              <Input
                                type="number"
                                min={0.05}
                                step={0.1}
                                aria-label={`Clip ${index + 1} source end`}
                                value={draft.end}
                                disabled={disabled}
                                onChange={(event) =>
                                  updateClipDraft(
                                    clip.id,
                                    { end: Number(event.target.value) || 0 },
                                    fallback,
                                  )
                                }
                                className="h-8 border-white/[0.08] bg-white/[0.03] text-xs"
                              />
                            </label>
                            <label className="space-y-1">
                              <span className="block text-[10px] uppercase tracking-[0.1em] text-zinc-500">
                                Volume
                              </span>
                              <Input
                                type="number"
                                min={0}
                                max={2}
                                step={0.05}
                                aria-label={`Clip ${index + 1} volume`}
                                value={draft.volume}
                                disabled={disabled}
                                onChange={(event) =>
                                  updateClipDraft(
                                    clip.id,
                                    {
                                      volume: Math.max(
                                        0,
                                        Math.min(2, Number(event.target.value) || 0),
                                      ),
                                    },
                                    fallback,
                                  )
                                }
                                className="h-8 border-white/[0.08] bg-white/[0.03] text-xs"
                              />
                            </label>
                            <label className="space-y-1">
                              <span className="block text-[10px] uppercase tracking-[0.1em] text-zinc-500">
                                Transition out
                              </span>
                              <select
                                aria-label={`Clip ${index + 1} transition`}
                                value={draft.transitionType}
                                disabled={disabled}
                                onChange={(event) =>
                                  updateClipDraft(
                                    clip.id,
                                    { transitionType: event.target.value as "cut" | "fade" },
                                    fallback,
                                  )
                                }
                                className="h-8 w-full rounded-lg border border-white/[0.08] bg-[#141414] px-2 text-xs text-zinc-100 outline-none focus:border-violet-400/40"
                              >
                                <option value="cut">Cut</option>
                                <option value="fade">Fade</option>
                              </select>
                            </label>
                            <label className="space-y-1">
                              <span className="block text-[10px] uppercase tracking-[0.1em] text-zinc-500">
                                Fade seconds
                              </span>
                              <Input
                                type="number"
                                min={0}
                                max={1}
                                step={0.05}
                                aria-label={`Clip ${index + 1} transition duration`}
                                value={draft.transitionDuration}
                                disabled={disabled || draft.transitionType !== "fade"}
                                onChange={(event) =>
                                  updateClipDraft(
                                    clip.id,
                                    {
                                      transitionDuration: Math.max(
                                        0,
                                        Math.min(1, Number(event.target.value) || 0),
                                      ),
                                    },
                                    fallback,
                                  )
                                }
                                className="h-8 border-white/[0.08] bg-white/[0.03] text-xs disabled:opacity-50"
                              />
                            </label>
                          </div>
                          <div className="mt-2 flex justify-end">
                            <Button
                              size="sm"
                              variant="secondary"
                              className="h-7 gap-1.5"
                              aria-label={`Save clip ${index + 1}`}
                              disabled={disabled}
                              onClick={() => void handleSaveClip(clip.id)}
                            >
                              {studioBusy === busyKey ? (
                                <Loader2 className="size-3 animate-spin" />
                              ) : (
                                <Save className="size-3" />
                              )}
                              Save clip
                            </Button>
                          </div>
                        </div>
                      );
                    })}
                  </div>

                  <div className="mt-3 rounded-lg border border-white/[0.06] bg-white/[0.02] p-3">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <p className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-[0.14em] text-zinc-500">
                        <Type className="size-3.5" /> Captions · {visibleCaptions.length}
                      </p>
                      <div className="flex flex-wrap items-center gap-2">
                        <Button
                          size="sm"
                          variant="secondary"
                          className="h-7 gap-1.5"
                          disabled={studioBusy !== null}
                          onClick={addCaptionDraft}
                        >
                          <Plus className="size-3" /> Add caption
                        </Button>
                        <Button
                          size="sm"
                          className="h-7 gap-1.5 bg-zinc-50 text-zinc-950 hover:bg-zinc-200"
                          disabled={studioBusy !== null}
                          onClick={() => void handleSaveCaptions()}
                        >
                          {studioBusy === "captions" ? (
                            <Loader2 className="size-3 animate-spin" />
                          ) : (
                            <Save className="size-3" />
                          )}
                          Save captions
                        </Button>
                      </div>
                    </div>
                    {visibleCaptions.length === 0 ? (
                      <p className="mt-2 text-[11px] leading-relaxed text-muted-foreground">
                        No captions in this timeline. Add one to burn text into preview and
                        final renders. Captions come from the blueprint on-screen text when
                        the reference had readable text.
                      </p>
                    ) : (
                      <div className="mt-2 space-y-2">
                        {visibleCaptions.map((row, index) => (
                          <div
                            key={row.id}
                            className="flex flex-wrap items-end gap-2 rounded-lg border border-white/[0.06] bg-white/[0.02] p-2"
                          >
                            <label className="min-w-[180px] flex-1 basis-48 space-y-1">
                              <span className="block text-[10px] uppercase tracking-[0.1em] text-zinc-500">
                                Caption {index + 1} text
                              </span>
                              <Input
                                aria-label={`Caption ${index + 1} text`}
                                value={row.text}
                                maxLength={240}
                                onChange={(event) =>
                                  updateCaptionDraft(row.id, { text: event.target.value })
                                }
                                className="h-8 border-white/[0.08] bg-white/[0.03] text-xs"
                              />
                            </label>
                            <label className="w-20 space-y-1">
                              <span className="block text-[10px] uppercase tracking-[0.1em] text-zinc-500">
                                Start (s)
                              </span>
                              <Input
                                type="number"
                                min={0}
                                step={0.1}
                                aria-label={`Caption ${index + 1} start`}
                                value={row.start}
                                onChange={(event) =>
                                  updateCaptionDraft(row.id, {
                                    start: Math.max(0, Number(event.target.value) || 0),
                                  })
                                }
                                className="h-8 border-white/[0.08] bg-white/[0.03] text-xs"
                              />
                            </label>
                            <label className="w-20 space-y-1">
                              <span className="block text-[10px] uppercase tracking-[0.1em] text-zinc-500">
                                End (s)
                              </span>
                              <Input
                                type="number"
                                min={0.05}
                                step={0.1}
                                aria-label={`Caption ${index + 1} end`}
                                value={row.end}
                                onChange={(event) =>
                                  updateCaptionDraft(row.id, {
                                    end: Number(event.target.value) || 0,
                                  })
                                }
                                className="h-8 border-white/[0.08] bg-white/[0.03] text-xs"
                              />
                            </label>
                            <Button
                              size="icon"
                              variant="ghost"
                              aria-label={`Remove caption ${index + 1}`}
                              className="size-8 shrink-0 text-zinc-400 hover:bg-red-500/10 hover:text-red-300"
                              disabled={studioBusy !== null}
                              onClick={() =>
                                setCaptionDrafts(
                                  visibleCaptions.filter((item) => item.id !== row.id),
                                )
                              }
                            >
                              <Trash2 className="size-3.5" />
                            </Button>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>

                  {visibleStyle && (
                    <div className="mt-3 rounded-lg border border-white/[0.06] bg-white/[0.02] p-3">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <p className="text-[11px] font-semibold uppercase tracking-[0.14em] text-zinc-500">
                          Caption style
                        </p>
                        <Button
                          size="sm"
                          variant="secondary"
                          className="h-7 gap-1.5"
                          aria-label="Save caption style"
                          disabled={studioBusy !== null}
                          onClick={() => void handleSaveCaptionStyle()}
                        >
                          {studioBusy === "style" ? (
                            <Loader2 className="size-3 animate-spin" />
                          ) : (
                            <Save className="size-3" />
                          )}
                          Save style
                        </Button>
                      </div>
                      <div className="mt-2 grid items-end gap-2 sm:grid-cols-2 lg:grid-cols-4">
                        <label className="space-y-1">
                          <span className="block text-[10px] uppercase tracking-[0.1em] text-zinc-500">
                            Preset
                          </span>
                          <select
                            aria-label="Caption style preset"
                            value={visibleStyle.preset}
                            onChange={(event) =>
                              setStyleDraft({
                                ...styleForm,
                                preset: event.target.value as BrandCaptionPreset,
                              })
                            }
                            className="h-8 w-full rounded-lg border border-white/[0.08] bg-[#141414] px-2 text-xs text-zinc-100 outline-none focus:border-violet-400/40"
                          >
                            <option value="bold_block">Bold block</option>
                            <option value="word_highlight">Word highlight</option>
                            <option value="minimal">Minimal outline</option>
                            <option value="none">Off</option>
                          </select>
                        </label>
                        <label className="space-y-1">
                          <span className="block text-[10px] uppercase tracking-[0.1em] text-zinc-500">
                            Font size
                          </span>
                          <Input
                            type="number"
                            min={8}
                            max={300}
                            aria-label="Caption style font size"
                            value={visibleStyle.font_size}
                            onChange={(event) =>
                              setStyleDraft({
                                ...styleForm,
                                font_size: Math.max(8, Number(event.target.value) || 64),
                              })
                            }
                            className="h-8 border-white/[0.08] bg-white/[0.03] text-xs"
                          />
                        </label>
                        <div className="flex items-center gap-3">
                          <label className="space-y-1">
                            <span className="block text-[10px] uppercase tracking-[0.1em] text-zinc-500">
                              Text
                            </span>
                            <input
                              type="color"
                              aria-label="Caption style color"
                              value={visibleStyle.color}
                              onChange={(event) =>
                                setStyleDraft({ ...styleForm, color: event.target.value })
                              }
                              className="h-8 w-10 cursor-pointer rounded-lg border border-white/[0.08] bg-transparent p-0.5"
                            />
                          </label>
                          <label className="space-y-1">
                            <span className="block text-[10px] uppercase tracking-[0.1em] text-zinc-500">
                              Highlight
                            </span>
                            <input
                              type="color"
                              aria-label="Caption style highlight"
                              value={visibleStyle.highlight_color}
                              onChange={(event) =>
                                setStyleDraft({
                                  ...styleForm,
                                  highlight_color: event.target.value,
                                })
                              }
                              className="h-8 w-10 cursor-pointer rounded-lg border border-white/[0.08] bg-transparent p-0.5"
                            />
                          </label>
                          <label className="space-y-1">
                            <span className="block text-[10px] uppercase tracking-[0.1em] text-zinc-500">
                              Box
                            </span>
                            <input
                              type="color"
                              aria-label="Caption style background"
                              value={visibleStyle.background}
                              onChange={(event) =>
                                setStyleDraft({ ...styleForm, background: event.target.value })
                              }
                              className="h-8 w-10 cursor-pointer rounded-lg border border-white/[0.08] bg-transparent p-0.5"
                            />
                          </label>
                        </div>
                        <label className="flex items-center gap-2 pb-1.5 text-xs text-zinc-300">
                          <input
                            type="checkbox"
                            aria-label="Caption style uppercase"
                            checked={visibleStyle.uppercase}
                            onChange={(event) =>
                              setStyleDraft({ ...styleForm, uppercase: event.target.checked })
                            }
                            className="size-3.5 accent-violet-500"
                          />
                          Uppercase
                        </label>
                      </div>
                    </div>
                  )}
                </Card>
              )}

              {matches && (
                <div className="space-y-3">
                  <div className="flex items-center justify-between px-1">
                    <p className="text-[11px] font-semibold uppercase tracking-[0.16em] text-zinc-500">
                      Shots · {matches.segments.length}
                    </p>
                  </div>
                  {matches.segments.map((segment) => {
                    const selected = segment.candidates.find(
                      (candidate) => candidate.candidate_id === segment.selected_candidate_id,
                    );
                    const options = visibleCandidates(segment);
                    return (
                      <Card
                        key={segment.segment_index}
                        className="gap-0 border-white/[0.07] bg-card/60 p-4"
                      >
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="grid size-6 shrink-0 place-items-center rounded-md border border-white/[0.08] bg-white/[0.03] text-xs font-medium text-zinc-300">
                            {segment.segment_index + 1}
                          </span>
                          <Badge className={cn("border text-[11px]", ROLE_BADGE[roleKey(segment.role)])}>
                            {roleLabel(segment.role)}
                          </Badge>
                          <span className="text-[11px] text-muted-foreground">
                            {formatOneDecimal(segment.duration_seconds)}
                          </span>
                          {selected ? (
                            <Badge className="ml-auto border border-emerald-400/25 bg-emerald-500/15 text-[11px] text-emerald-200">
                              Matched · {percent(selected.score)}
                            </Badge>
                          ) : (
                            <Badge className="ml-auto border border-amber-400/25 bg-amber-500/15 text-[11px] text-amber-200">
                              Missing
                            </Badge>
                          )}
                        </div>

                        <div className="mt-2 space-y-0.5 text-[11px] leading-relaxed text-muted-foreground">
                          <p>
                            <span className="text-zinc-400">Meaning search:</span>{" "}
                            {segment.semantic_query || "—"}
                          </p>
                          <p>
                            <span className="text-zinc-400">Visual search:</span>{" "}
                            {segment.visual_query || "—"}
                          </p>
                        </div>

                        {!selected && (
                          <div className="mt-2.5 flex items-start gap-2 rounded-lg border border-amber-400/20 bg-amber-500/[0.06] px-3 py-2 text-[11px] text-amber-200">
                            <CircleAlert className="mt-0.5 size-3.5 shrink-0" />
                            <span>
                              {segment.reason === "below_threshold" && segment.best_score !== null
                                ? `The best clip scored below the match threshold (${percent(segment.best_score)}). Pick a clip below to fill this shot.`
                                : "No footage in this project fits this shot yet. Upload or sync more footage, or match again."}
                            </span>
                          </div>
                        )}

                        {options.length > 0 && (
                          <div className="mt-3 space-y-2">
                            {selected && (
                              <p className="text-[10px] font-semibold uppercase tracking-[0.16em] text-zinc-500">
                                Selected clip
                              </p>
                            )}
                            {options.map((candidate) => {
                              const isSelected =
                                candidate.candidate_id === segment.selected_candidate_id;
                              const busy = savingSegment === segment.segment_index;
                              return (
                                <div
                                  key={candidate.candidate_id}
                                  className={cn(
                                    "flex flex-wrap items-center gap-3 rounded-lg border p-2",
                                    isSelected
                                      ? "border-emerald-400/25 bg-emerald-500/[0.06]"
                                      : "border-white/[0.06] bg-white/[0.02]",
                                  )}
                                >
                                  <span className="block h-12 w-9 shrink-0 overflow-hidden rounded bg-black/40">
                                    {/* eslint-disable-next-line @next/next/no-img-element -- authenticated thumbnail route */}
                                    <img
                                      src={`/api/footage/${candidate.footage_id}/thumbnail`}
                                      alt=""
                                      className="h-full w-full object-cover"
                                      loading="lazy"
                                    />
                                  </span>
                                  <div className="min-w-0 flex-1 basis-40">
                                    <p className="truncate text-xs font-medium text-zinc-100">
                                      {candidate.footage_title}
                                    </p>
                                    <p className="mt-0.5 text-[11px] text-muted-foreground">
                                      {formatClock(candidate.footage_duration_seconds)} source ·
                                      use {candidate.source_start_seconds.toFixed(1)}s–
                                      {candidate.source_end_seconds.toFixed(1)}s
                                    </p>
                                    <p className="mt-0.5 text-[10px] text-muted-foreground/80">
                                      Score {percent(candidate.score)} · text{" "}
                                      {percent(candidate.text_similarity)} · visual{" "}
                                      {percent(candidate.visual_similarity)}
                                    </p>
                                  </div>
                                  {isSelected ? (
                                    <Badge className="border border-emerald-400/25 bg-emerald-500/15 text-[10px] text-emerald-200">
                                      In timeline
                                    </Badge>
                                  ) : (
                                    <Button
                                      size="sm"
                                      variant="secondary"
                                      className="h-7 shrink-0 gap-1.5"
                                      disabled={busy}
                                      aria-label={`Use ${candidate.footage_title} for shot ${segment.segment_index + 1}`}
                                      onClick={() =>
                                        void handleUseCandidate(
                                          segment.segment_index,
                                          candidate.candidate_id,
                                        )
                                      }
                                    >
                                      {busy ? (
                                        <Loader2 className="size-3 animate-spin" />
                                      ) : (
                                        <Check className="size-3" />
                                      )}
                                      Use clip
                                    </Button>
                                  )}
                                </div>
                              );
                            })}
                            {selected && !options.some((item) => item.candidate_id === selected.candidate_id) && (
                              <p className="text-[11px] text-muted-foreground">
                                The selected clip is not in the top list.
                              </p>
                            )}
                          </div>
                        )}
                        {options.length === 0 && (
                          <p className="mt-2.5 text-[11px] text-muted-foreground">
                            No candidate clips for this shot.
                          </p>
                        )}
                      </Card>
                    );
                  })}
                </div>
              )}

              <Card className="gap-0 border-white/[0.07] bg-card/60 p-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <p className="text-[10px] font-semibold uppercase tracking-[0.18em] text-violet-300/80">
                      Renders
                    </p>
                    <h2 className="mt-0.5 text-base font-semibold tracking-tight text-zinc-50">
                      {renders.length === 0
                        ? "No renders yet"
                        : `${renders.length} ${renders.length === 1 ? "render" : "renders"}`}
                    </h2>
                  </div>
                  {timeline && (
                    <p className="text-[11px] text-muted-foreground">
                      Timeline · {formatClock(timeline.duration_seconds)} ·{" "}
                      {timeline.clips.length} clips
                    </p>
                  )}
                </div>

                                  {renders.length === 0 ? (
                  <p className="mt-2 text-xs leading-relaxed text-muted-foreground">
                    {timeline
                      ? "Click Render preview for a 540 px draft or Render final at the Brand Kit format (default 1080 × 1920)."
                      : "Match footage first, then render the timeline."}
                  </p>
                ) : (
                  <div className="mt-3 space-y-2">
                    {renders.map((render) => {
                      const status = renderStatusMeta(render.status, render.progress);
                      const preview = renderIsPreview(render);
                      const width = renderOptionNumber(render, "width");
                      const height = renderOptionNumber(render, "height");
                      return (
                        <div
                          key={render.id}
                          className="rounded-lg border border-white/[0.06] bg-white/[0.02] p-3"
                        >
                          <div className="flex flex-wrap items-center gap-2">
                            <span className="text-xs font-medium text-zinc-100">
                              {preview ? "Preview render" : "Final render"}
                            </span>
                            {width && height && (
                              <span className="text-[11px] text-muted-foreground">
                                {width} × {height}
                              </span>
                            )}
                            <Badge className={cn("ml-auto border text-[10px]", status.className)}>
                              {status.label}
                            </Badge>
                          </div>

                          <div className="mt-2 flex flex-wrap items-center gap-3">
                            {render.thumbnail_storage_key && (
                              <span className="block h-14 w-10 shrink-0 overflow-hidden rounded bg-black/40">
                                {/* eslint-disable-next-line @next/next/no-img-element -- authenticated thumbnail route */}
                                <img
                                  src={`/api/renders/${render.id}/thumbnail`}
                                  alt=""
                                  className="h-full w-full object-cover"
                                  loading="lazy"
                                />
                              </span>
                            )}
                            <div className="min-w-0 flex-1 basis-36 text-[11px] text-muted-foreground">
                              <p>
                                {render.duration_seconds !== null
                                  ? formatClock(render.duration_seconds)
                                  : "—"}{" "}
                                · {formatBytes(render.size_bytes)}
                              </p>
                              <p className="mt-0.5">
                                {new Date(render.created_at).toLocaleString()}
                              </p>
                            </div>
                            {render.status === "ready" && (
                              <div className="flex shrink-0 items-center gap-2">
                                <Button
                                  size="sm"
                                  variant="secondary"
                                  className="h-7 gap-1.5"
                                  onClick={() => setPreviewRender(render)}
                                >
                                  <Play className="size-3" />
                                  Play
                                </Button>
                                <a
                                  href={`/api/renders/${render.id}/video`}
                                  download={`render-${render.id.slice(0, 8)}.mp4`}
                                  className="inline-flex h-7 items-center gap-1.5 rounded-lg border border-white/[0.08] bg-white/[0.03] px-2.5 text-xs text-zinc-200 transition-colors hover:bg-white/[0.07]"
                                >
                                  <Download className="size-3" />
                                  Download
                                </a>
                              </div>
                            )}
                            {render.status === "failed" && (
                              <Button
                                size="sm"
                                variant="secondary"
                                className="h-7 shrink-0 gap-1.5"
                                disabled={retryingRenderId === render.id}
                                onClick={() => void handleRetryRender(render.id)}
                              >
                                {retryingRenderId === render.id ? (
                                  <Loader2 className="size-3 animate-spin" />
                                ) : (
                                  <RotateCcw className="size-3" />
                                )}
                                Retry render
                              </Button>
                            )}
                          </div>

                          {(render.status === "queued" || render.status === "processing") && (
                            <div className="mt-2 h-1 overflow-hidden rounded-full bg-white/10">
                              <div
                                className="h-full rounded-full bg-sky-400 transition-all"
                                style={{ width: `${Math.max(4, render.progress)}%` }}
                              />
                            </div>
                          )}
                          {render.error && (
                            <p className="mt-2 break-words text-[11px] text-red-300">
                              {render.error}
                            </p>
                          )}
                        </div>
                      );
                    })}
                  </div>
                )}
              </Card>
            </>
          )}
        </section>
      </div>

      <Dialog
        open={previewRender !== null}
        onOpenChange={(open) => {
          if (!open) setPreviewRender(null);
        }}
      >
        <DialogContent className="max-h-[92vh] gap-0 overflow-y-auto p-0 sm:max-w-3xl">
          <DialogHeader className="border-b border-white/[0.06] px-5 py-4">
            <DialogTitle>{detail?.title ?? "Render"}</DialogTitle>
            <DialogDescription>
              {previewRender
                ? `${renderIsPreview(previewRender) ? "Preview render" : "Final render"} · ${
                    renderOptionNumber(previewRender, "width") ?? "—"
                  } × ${renderOptionNumber(previewRender, "height") ?? "—"} · ${
                    previewRender.duration_seconds !== null
                      ? formatClock(previewRender.duration_seconds)
                      : "—"
                  }`
                : ""}
            </DialogDescription>
          </DialogHeader>
          <div className="bg-black/60 p-3">
            {previewRender && (
              <video
                key={previewRender.id}
                className="mx-auto max-h-[70vh] w-auto max-w-full"
                controls
                playsInline
                preload="metadata"
                poster={`/api/renders/${previewRender.id}/thumbnail`}
                src={`/api/renders/${previewRender.id}/video`}
              />
            )}
          </div>
          <div className="flex flex-wrap items-center justify-between gap-3 border-t border-white/[0.06] px-5 py-3">
            <p className="text-xs text-muted-foreground">
              Rendered from your own footage with the blueprint cuts and pacing.
            </p>
            {previewRender && (
              <a
                href={`/api/renders/${previewRender.id}/video`}
                download={`render-${previewRender.id.slice(0, 8)}.mp4`}
                className="inline-flex h-8 items-center gap-1.5 rounded-lg bg-zinc-50 px-3 text-xs font-medium text-zinc-950 transition-colors hover:bg-zinc-200"
              >
                <Download className="size-3.5" />
                Download MP4
              </a>
            )}
          </div>
        </DialogContent>
      </Dialog>

      <AlertDialog
        open={deleteOpen}
        onOpenChange={(open) => {
          if (!open && !deleting) setDeleteOpen(false);
        }}
      >
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>
              Delete “{detail ? detail.title : "content"}”?
            </AlertDialogTitle>
            <AlertDialogDescription>
              This removes the content item, its timeline, every render and the
              stored files. Your footage and reference videos stay. This action
              cannot be undone.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel disabled={deleting}>Cancel</AlertDialogCancel>
            <Button
              variant="destructive"
              className="h-8 gap-1.5"
              disabled={deleting}
              onClick={() => void confirmDelete()}
            >
              {deleting && <Loader2 className="size-3.5 animate-spin" />}
              Delete content
            </Button>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}
