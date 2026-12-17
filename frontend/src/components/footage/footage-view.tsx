"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { toast } from "sonner";
import {
  CheckCircle2,
  CircleAlert,
  Film,
  Loader2,
  MoreHorizontal,
  Play,
  RefreshCw,
  Search,
  Trash2,
  Upload,
  X,
} from "lucide-react";
import { CleanupPanel } from "@/components/footage/cleanup-panel";
import { DrivePanel } from "@/components/footage/drive-panel";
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
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Input } from "@/components/ui/input";
import {
  completeFootageUpload,
  createFootageUpload,
  deleteFootage,
  getFootageDetails,
  reprocessFootage,
  retryFootageJob,
} from "@/lib/actions/footage";
import type {
  DriveFolder,
  FeaturesHealth,
  FootageAsset,
  FootageScene,
  TranscriptResponse,
} from "@/lib/api/types";
import { cn } from "@/lib/utils";

const ALLOWED_EXTENSIONS = [".mp4", ".mov", ".webm", ".mkv", ".m4v"];
const MAX_UPLOAD_BYTES = 2 * 1024 * 1024 * 1024;

interface FootageDetails {
  asset: FootageAsset;
  scenes: FootageScene[];
  transcript: TranscriptResponse;
}

interface UploadItem {
  id: string;
  name: string;
  size: number;
  progress: number;
  status: "uploading" | "completing" | "queued" | "error";
  error?: string;
}

interface FootageViewProps {
  projectId: string;
  projectName: string;
  assets: FootageAsset[];
  total: number;
  query: { q: string; orientation: string };
  searchSemantic: boolean | null;
  initialError: string | null;
  features: FeaturesHealth | null;
  drive: {
    configured: boolean;
    configuredDetail: string | null;
    connected: boolean;
    accountLabel: string | null;
    folders: DriveFolder[];
    error: string | null;
  };
  flash: string | null;
}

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

function formatBytes(bytes: number | null): string {
  if (bytes === null || !Number.isFinite(bytes)) return "—";
  if (bytes < 1024) return `${bytes} B`;
  const units = ["KB", "MB", "GB", "TB"];
  let value = bytes / 1024;
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit += 1;
  }
  return `${value >= 100 ? Math.round(value) : value.toFixed(1)} ${units[unit]}`;
}

function jobLabel(kind: string): string {
  switch (kind) {
    case "ingest_footage":
      return "Ingesting";
    case "transcribe_footage":
      return "Transcribing";
    case "analyze_footage":
      return "Analyzing";
    case "embed_footage":
      return "Indexing";
    case "sync_drive_folder":
      return "Syncing Drive";
    case "suggest_clips":
      return "Finding clips";
    case "extract_clip":
      return "Extracting clip";
    case "cleanup_footage":
      return "Cleaning up";
    default:
      return "Working";
  }
}

function isJobActive(asset: FootageAsset): boolean {
  return (
    asset.job !== null &&
    (asset.job.status === "queued" || asset.job.status === "running")
  );
}

function needsPolling(asset: FootageAsset): boolean {
  return (
    asset.status === "pending" ||
    asset.status === "processing" ||
    (asset.status === "ready" && isJobActive(asset))
  );
}

function statusMeta(asset: FootageAsset): { label: string; className: string } {
  if (asset.status === "failed") {
    return {
      label: "Failed",
      className: "border-red-400/25 bg-red-500/20 text-red-200",
    };
  }
  if (asset.status === "pending") {
    return {
      label: "Queued",
      className: "border-amber-400/25 bg-amber-500/20 text-amber-100",
    };
  }
  if (asset.status === "processing") {
    return {
      label: `Processing ${asset.job?.progress ?? 0}%`,
      className: "border-sky-400/25 bg-sky-500/20 text-sky-100",
    };
  }
  if (asset.job && isJobActive(asset)) {
    return {
      label: `${jobLabel(asset.job.kind)} ${asset.job.progress}%`,
      className: "border-sky-400/25 bg-sky-500/20 text-sky-100",
    };
  }
  return {
    label: "Ready",
    className: "border-emerald-400/25 bg-emerald-500/20 text-emerald-200",
  };
}

function assetName(asset: FootageAsset): string {
  return asset.title || asset.filename;
}

interface AssetCardProps {
  asset: FootageAsset;
  query: string;
  busy: boolean;
  onPreview: (asset: FootageAsset) => void;
  onReprocess: (asset: FootageAsset) => void;
  onRetry: (asset: FootageAsset) => void;
  onDelete: (asset: FootageAsset) => void;
}

function AssetCard({
  asset,
  query,
  busy,
  onPreview,
  onReprocess,
  onRetry,
  onDelete,
}: AssetCardProps) {
  const status = statusMeta(asset);
  const processing = needsPolling(asset);
  const progress =
    asset.job?.progress ??
    (asset.status === "processing" ? 35 : asset.status === "pending" ? 5 : 0);
  const name = assetName(asset);
  const metaParts = [
    asset.width && asset.height ? `${asset.width} × ${asset.height}` : null,
    asset.size_bytes !== null ? formatBytes(asset.size_bytes) : null,
    asset.source_type === "google_drive"
      ? "Drive"
      : asset.source_type === "clip"
        ? asset.tags.includes("cleaned")
          ? "Cleaned"
          : "Clip"
        : null,
  ].filter(Boolean);
  // When a semantic search is active, show the score so the ranking is clear.
  const rawSimilarity = (asset as { similarity?: number }).similarity;
  const similarity =
    query && typeof rawSimilarity === "number" ? rawSimilarity : null;

  return (
    <Card className="gap-0 overflow-hidden border-white/[0.07] bg-card/60 py-0 transition-colors hover:border-white/[0.14]">
      <button
        type="button"
        onClick={() => onPreview(asset)}
        className="group relative block aspect-video w-full cursor-pointer overflow-hidden bg-black/50"
        aria-label={`Preview ${name}`}
      >
        {asset.thumbnail_storage_key ? (
          // eslint-disable-next-line @next/next/no-img-element -- authenticated thumbnail route
          <img
            src={`/api/footage/${asset.id}/thumbnail`}
            alt=""
            className="h-full w-full object-cover transition-transform duration-300 group-hover:scale-[1.02]"
            loading="lazy"
          />
        ) : (
          <div className="flex h-full w-full items-center justify-center">
            <Film className="size-8 text-zinc-700" />
          </div>
        )}
        <span className="absolute left-2 top-2">
          <Badge className={cn("backdrop-blur-sm", status.className)}>
            {processing && <Loader2 className="size-3 animate-spin" />}
            {status.label}
          </Badge>
        </span>
        {asset.duration_seconds !== null && (
          <span className="absolute bottom-2 right-2 rounded bg-black/70 px-1.5 py-0.5 text-[11px] font-medium text-zinc-200">
            {formatDuration(asset.duration_seconds)}
          </span>
        )}
        {processing && (
          <span className="absolute inset-x-0 bottom-0 h-1 bg-black/40">
            <span
              className="block h-full bg-sky-400 transition-all"
              style={{ width: `${progress}%` }}
            />
          </span>
        )}
        <span className="pointer-events-none absolute inset-0 flex items-center justify-center opacity-0 transition-opacity group-hover:opacity-100">
          <span className="grid size-10 place-items-center rounded-full bg-black/60 text-white backdrop-blur-sm">
            <Play className="size-4 fill-current" />
          </span>
        </span>
      </button>

      <div className="space-y-2.5 p-3.5">
        <div className="min-w-0">
          <p className="truncate text-sm font-medium text-zinc-100" title={asset.filename}>
            {name}
          </p>
          <p className="mt-0.5 truncate text-xs text-muted-foreground">
            {metaParts.length > 0 ? metaParts.join(" · ") : "No file details yet"}
          </p>
        </div>

        {(asset.category || asset.tags.length > 0) && (
          <div className="flex flex-wrap items-center gap-1">
            {asset.category && (
              <Badge
                variant="secondary"
                className="bg-violet-500/15 text-violet-200 capitalize"
              >
                {asset.category}
              </Badge>
            )}
            {asset.tags.slice(0, 3).map((tag) => (
              <span
                key={tag}
                className="rounded bg-white/[0.04] px-1.5 py-0.5 text-[11px] text-zinc-400"
              >
                #{tag}
              </span>
            ))}
            {asset.tags.length > 3 && (
              <span className="text-[11px] text-muted-foreground">
                +{asset.tags.length - 3}
              </span>
            )}
          </div>
        )}

        {similarity !== null && (
          <p className="text-[11px] text-violet-300/90">
            Meaning match {Math.round(similarity * 100)}%
          </p>
        )}

        {asset.status === "failed" && asset.processing_error && (
          <p className="line-clamp-2 text-xs leading-relaxed text-red-300/90">
            {asset.processing_error}
          </p>
        )}

        {asset.status === "ready" && asset.description && (
          <p className="line-clamp-2 text-xs leading-relaxed text-muted-foreground">
            {asset.description}
          </p>
        )}

        <div className="flex items-center gap-1.5 pt-0.5">
          <Button
            size="sm"
            variant="secondary"
            className="h-7 flex-1 gap-1.5"
            onClick={() => onPreview(asset)}
          >
            <Play className="size-3.5" /> Preview
          </Button>
          {asset.status === "failed" && (
            <Button
              size="sm"
              variant="outline"
              className="h-7 gap-1.5 border-white/10 bg-white/[0.03]"
              onClick={() => (asset.job ? onRetry(asset) : onReprocess(asset))}
              disabled={busy}
            >
              <RefreshCw className={cn("size-3.5", busy && "animate-spin")} />
              Retry
            </Button>
          )}
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button
                variant="ghost"
                size="icon-sm"
                aria-label={`Actions for ${name}`}
              >
                <MoreHorizontal className="size-4" />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="w-40">
              <DropdownMenuItem onSelect={() => onPreview(asset)}>
                <Play className="size-3.5" /> Preview
              </DropdownMenuItem>
              <DropdownMenuItem onSelect={() => onReprocess(asset)} disabled={busy}>
                <RefreshCw className="size-3.5" /> Reprocess
              </DropdownMenuItem>
              <DropdownMenuSeparator />
              <DropdownMenuItem
                className="text-red-300 focus:text-red-200"
                onSelect={() => onDelete(asset)}
              >
                <Trash2 className="size-3.5" /> Delete
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        </div>
      </div>
    </Card>
  );
}

function Info({ label, value }: { label: string; value: string }) {
  return (
    <div className="min-w-0">
      <dt className="text-[11px] uppercase tracking-wider text-muted-foreground/80">
        {label}
      </dt>
      <dd className="mt-0.5 truncate text-zinc-200 capitalize">{value}</dd>
    </div>
  );
}

export function FootageView({
  projectId,
  projectName,
  assets,
  total,
  query,
  searchSemantic,
  initialError,
  features,
  drive,
  flash,
}: FootageViewProps) {
  const router = useRouter();
  const fileInputRef = useRef<HTMLInputElement>(null);
  const dragDepth = useRef(0);

  const [uploads, setUploads] = useState<UploadItem[]>([]);
  const [dragOver, setDragOver] = useState(false);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [previewAsset, setPreviewAsset] = useState<FootageAsset | null>(null);
  const [details, setDetails] = useState<FootageDetails | null>(null);
  const [detailsLoading, setDetailsLoading] = useState(false);
  const [detailsError, setDetailsError] = useState<string | null>(null);
  const [deleteCandidate, setDeleteCandidate] = useState<FootageAsset | null>(null);
  const [deleting, setDeleting] = useState(false);

  const storageReady = features === null || features.storage.status === "configured";
  const uploading = uploads.some(
    (item) => item.status === "uploading" || item.status === "completing",
  );
  const activeProcessing = assets.some(needsPolling);

  // Poll the server component while any import or upload is still running.
  useEffect(() => {
    if (!activeProcessing && !uploading) return;
    const interval = setInterval(() => router.refresh(), 3500);
    return () => clearInterval(interval);
  }, [activeProcessing, uploading, router]);

  useEffect(() => {
    if (!previewAsset) return;
    let cancelled = false;
    (async () => {
      const result = await getFootageDetails(previewAsset.id);
      if (cancelled) return;
      if (result.ok) {
        setDetails(result.data);
        setDetailsError(null);
      } else {
        setDetailsError(result.error);
      }
      setDetailsLoading(false);
    })();
    return () => {
      cancelled = true;
    };
  }, [previewAsset]);

  function openPreview(asset: FootageAsset) {
    setPreviewAsset(asset);
    setDetails(null);
    setDetailsError(null);
    setDetailsLoading(true);
  }

  const patchUpload = useCallback((id: string, patch: Partial<UploadItem>) => {
    setUploads((previous) =>
      previous.map((item) => (item.id === id ? { ...item, ...patch } : item)),
    );
  }, []);

  async function uploadOne(file: File) {
    const id = crypto.randomUUID();
    setUploads((previous) => [
      ...previous,
      { id, name: file.name, size: file.size, progress: 0, status: "uploading" },
    ]);

    const lower = file.name.toLowerCase();
    if (!ALLOWED_EXTENSIONS.some((extension) => lower.endsWith(extension))) {
      patchUpload(id, {
        status: "error",
        error: "Unsupported file type. Use MP4, MOV, WebM, MKV or M4V.",
      });
      return;
    }
    if (file.size <= 0) {
      patchUpload(id, { status: "error", error: "The file is empty." });
      return;
    }
    if (file.size > MAX_UPLOAD_BYTES) {
      patchUpload(id, { status: "error", error: "Files must be 2 GB or smaller." });
      return;
    }

    const created = await createFootageUpload({
      projectId,
      filename: file.name,
      sizeBytes: file.size,
      mimeType: file.type || undefined,
    });
    if (!created.ok) {
      patchUpload(id, { status: "error", error: created.error });
      return;
    }

    const { asset, upload } = created.data;
    let finished = false;
    try {
      await new Promise<void>((resolve, reject) => {
        const xhr = new XMLHttpRequest();
        xhr.open(upload.method || "PUT", upload.url, true);
        xhr.upload.onprogress = (event) => {
          if (event.lengthComputable && event.total > 0) {
            patchUpload(id, {
              progress: Math.min(95, Math.round((event.loaded / event.total) * 95)),
            });
          }
        };
        xhr.onload = () => {
          if (xhr.status >= 200 && xhr.status < 300) {
            resolve();
          } else if (xhr.status === 413) {
            reject(new Error("The file is too large for storage."));
          } else {
            reject(new Error(`The storage upload failed (status ${xhr.status}).`));
          }
        };
        xhr.onerror = () =>
          reject(new Error("The upload failed. Check your connection and try again."));
        xhr.onabort = () => reject(new Error("The upload was canceled."));
        xhr.send(file);
      });

      patchUpload(id, { status: "completing", progress: 97 });
      const completed = await completeFootageUpload(asset.id);
      if (!completed.ok) {
        throw new Error(completed.error);
      }
      finished = true;
      patchUpload(id, { status: "queued", progress: 100 });
      toast.success(`${file.name} uploaded. Processing started.`);
      router.refresh();
    } catch (error) {
      const message =
        error instanceof Error ? error.message : "The upload failed.";
      patchUpload(id, { status: "error", error: message });
      if (!finished) {
        // Remove the pending record and any partly stored object.
        await deleteFootage(asset.id);
      }
    }
  }

  async function uploadFiles(files: File[]) {
    if (!storageReady) {
      toast.error("File storage is not configured on the backend.");
      return;
    }
    for (const file of files) {
      await uploadOne(file);
    }
  }

  async function handleReprocess(asset: FootageAsset) {
    setBusyId(asset.id);
    const result = await reprocessFootage(asset.id);
    setBusyId(null);
    if (!result.ok) {
      toast.error(result.error);
      return;
    }
    toast.success("Processing queued again.");
    router.refresh();
  }

  async function handleRetry(asset: FootageAsset) {
    if (!asset.job) {
      await handleReprocess(asset);
      return;
    }
    setBusyId(asset.id);
    const result = await retryFootageJob(asset.job.id);
    setBusyId(null);
    if (!result.ok) {
      toast.error(result.error);
      return;
    }
    toast.success("Job queued again.");
    router.refresh();
  }

  function closePreview() {
    setPreviewAsset(null);
    setDetails(null);
    setDetailsError(null);
    setDetailsLoading(false);
  }

  async function confirmDelete() {
    if (!deleteCandidate) return;
    setDeleting(true);
    const target = deleteCandidate;
    const result = await deleteFootage(target.id);
    setDeleting(false);
    if (!result.ok) {
      toast.error(result.error);
      return;
    }
    setDeleteCandidate(null);
    if (previewAsset?.id === target.id) closePreview();
    toast.success("Footage deleted.");
    router.refresh();
  }

  const hasFilters = query.q.length > 0 || query.orientation.length > 0;
  const previewDisplay = details?.asset ?? previewAsset;
  const transcriptionNote =
    features && features.transcription.status !== "configured"
      ? "Transcription is not configured on the backend, so this clip has no transcript."
      : "No speech was detected in this clip.";

  return (
    <div
      className="space-y-6"
      onDragEnter={(event) => {
        if (!event.dataTransfer?.types.includes("Files")) return;
        dragDepth.current += 1;
        setDragOver(true);
      }}
      onDragOver={(event) => {
        if (!event.dataTransfer?.types.includes("Files")) return;
        event.preventDefault();
        event.dataTransfer.dropEffect = "copy";
      }}
      onDragLeave={(event) => {
        if (!event.dataTransfer?.types.includes("Files")) return;
        dragDepth.current = Math.max(0, dragDepth.current - 1);
        if (dragDepth.current === 0) setDragOver(false);
      }}
      onDrop={(event) => {
        if (!event.dataTransfer?.files.length) return;
        event.preventDefault();
        dragDepth.current = 0;
        setDragOver(false);
        void uploadFiles(Array.from(event.dataTransfer.files));
      }}
    >
      <div className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <div className="flex items-center gap-2.5">
            <h1 className="text-2xl font-semibold tracking-tight text-zinc-50">Footage</h1>
            <Badge variant="secondary" className="bg-white/[0.06] text-zinc-300">
              {total} {total === 1 ? "clip" : "clips"}
            </Badge>
          </div>
          <p className="mt-1.5 max-w-2xl text-sm leading-relaxed text-muted-foreground">
            Upload clips or import from Google Drive for{" "}
            <span className="text-zinc-300">{projectName}</span>. The worker builds
            a preview, thumbnail, scene cuts, transcript and search index for each
            video.
          </p>
          {features && (
            <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-1.5 text-[11px] text-muted-foreground">
              {[
                { label: "Storage", feature: features.storage },
                { label: "Transcription", feature: features.transcription },
                { label: "Search index", feature: features.embeddings },
                { label: "AI descriptions", feature: features.ai },
              ].map(({ label, feature }) => (
                <span
                  key={label}
                  className="inline-flex items-center gap-1.5"
                  title={feature.detail ?? undefined}
                >
                  <span
                    className={cn(
                      "size-1.5 rounded-full",
                      feature.status === "configured"
                        ? "bg-emerald-400"
                        : feature.status === "disabled"
                          ? "bg-zinc-500"
                          : "bg-amber-400",
                    )}
                  />
                  {label}:{" "}
                  {feature.status === "configured"
                    ? "on"
                    : feature.status === "disabled"
                      ? "disabled"
                      : "not configured"}
                </span>
              ))}
            </div>
          )}
        </div>
      </div>

      {!storageReady && (
        <div className="flex items-start gap-3 rounded-xl border border-red-400/20 bg-red-500/[0.07] px-4 py-3 text-sm">
          <CircleAlert className="mt-0.5 size-4 shrink-0 text-red-300" />
          <div className="space-y-1">
            <p className="font-medium text-red-100">File storage is not configured</p>
            <p className="text-xs leading-relaxed text-red-200/80">
              {features?.storage.detail ??
                "Add SUPABASE_URL, SUPABASE_SECRET_KEY and SUPABASE_STORAGE_BUCKET to the backend environment to allow uploads."}
            </p>
          </div>
        </div>
      )}

      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_360px]">
        <div
          className={cn(
            "relative overflow-hidden rounded-2xl border border-dashed px-5 py-6 transition-colors",
            dragOver
              ? "border-violet-400/60 bg-violet-500/[0.08]"
              : "border-white/[0.12] bg-card/50",
          )}
        >
          <div className="pointer-events-none absolute left-1/2 top-0 h-28 w-[360px] -translate-x-1/2 rounded-full bg-violet-600/10 blur-3xl" />
          <div className="relative flex h-full flex-col items-start gap-4 sm:flex-row sm:items-center sm:justify-between">
            <div className="flex items-start gap-3">
              <div className="grid size-10 shrink-0 place-items-center rounded-xl border border-white/[0.08] bg-white/[0.03] text-violet-300">
                <Upload className="size-4.5" />
              </div>
              <div>
                <h2 className="text-sm font-medium text-zinc-100">
                  {dragOver ? "Drop videos to upload" : "Upload videos"}
                </h2>
                <p className="mt-0.5 max-w-md text-xs leading-relaxed text-muted-foreground">
                  Drag files here or choose them from your device. MP4, MOV, WebM,
                  MKV or M4V, up to 2 GB each. You can keep working while clips
                  process.
                </p>
              </div>
            </div>
            <Button
              className="h-9 shrink-0 gap-1.5 bg-zinc-50 px-3.5 text-zinc-950 hover:bg-zinc-200"
              onClick={() => fileInputRef.current?.click()}
              disabled={!storageReady || uploading}
            >
              {uploading ? (
                <Loader2 className="size-4 animate-spin" />
              ) : (
                <Upload className="size-4" />
              )}
              Upload videos
            </Button>
            <input
              ref={fileInputRef}
              type="file"
              multiple
              accept=".mp4,.mov,.webm,.mkv,.m4v,video/mp4,video/quicktime,video/webm,video/x-matroska"
              className="hidden"
              onChange={(event) => {
                const files = Array.from(event.target.files ?? []);
                event.target.value = "";
                if (files.length > 0) void uploadFiles(files);
              }}
            />
          </div>
        </div>

        <DrivePanel
          projectId={projectId}
          configured={drive.configured}
          configuredDetail={drive.configuredDetail}
          connected={drive.connected}
          accountLabel={drive.accountLabel}
          folders={drive.folders}
          error={drive.error}
          flash={flash}
        />
      </div>

      {uploads.length > 0 && (
        <div className="rounded-2xl border border-white/[0.07] bg-card/60 p-4">
          <div className="mb-2.5 flex items-center justify-between">
            <h2 className="text-sm font-medium text-zinc-100">Uploads</h2>
            {uploads.some((item) => item.status === "queued" || item.status === "error") && (
              <Button
                variant="ghost"
                size="xs"
                className="text-muted-foreground"
                onClick={() =>
                  setUploads((previous) =>
                    previous.filter(
                      (item) =>
                        item.status === "uploading" || item.status === "completing",
                    ),
                  )
                }
              >
                Clear finished
              </Button>
            )}
          </div>
          <ul className="space-y-2.5">
            {uploads.map((item) => {
              const statusText =
                item.status === "uploading"
                  ? `Uploading ${item.progress}%`
                  : item.status === "completing"
                    ? "Finishing upload…"
                    : item.status === "queued"
                      ? "Uploaded. Processing queued."
                      : (item.error ?? "Upload failed.");
              return (
                <li key={item.id} className="flex items-start gap-3">
                  <div className="mt-0.5 grid size-7 shrink-0 place-items-center rounded-lg border border-white/[0.06] bg-white/[0.03]">
                    {item.status === "error" ? (
                      <CircleAlert className="size-3.5 text-red-300" />
                    ) : item.status === "queued" ? (
                      <CheckCircle2 className="size-3.5 text-emerald-300" />
                    ) : (
                      <Loader2 className="size-3.5 animate-spin text-sky-300" />
                    )}
                  </div>
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center justify-between gap-2">
                      <p className="truncate text-xs font-medium text-zinc-200">
                        {item.name}{" "}
                        <span className="ml-1 font-normal text-muted-foreground">
                          {formatBytes(item.size)}
                        </span>
                      </p>
                      {(item.status === "queued" || item.status === "error") && (
                        <button
                          type="button"
                          aria-label={`Dismiss ${item.name}`}
                          className="text-muted-foreground hover:text-zinc-200"
                          onClick={() =>
                            setUploads((previous) =>
                              previous.filter((upload) => upload.id !== item.id),
                            )
                          }
                        >
                          <X className="size-3.5" />
                        </button>
                      )}
                    </div>
                    {(item.status === "uploading" || item.status === "completing") && (
                      <div className="mt-1.5 h-1 w-full overflow-hidden rounded-full bg-white/[0.06]">
                        <div
                          className="h-full rounded-full bg-violet-400 transition-all"
                          style={{ width: `${item.progress}%` }}
                        />
                      </div>
                    )}
                    <p
                      className={cn(
                        "mt-1 text-[11px]",
                        item.status === "error"
                          ? "text-red-300"
                          : "text-muted-foreground",
                      )}
                    >
                      {statusText}
                    </p>
                  </div>
                </li>
              );
            })}
          </ul>
        </div>
      )}

      <form action="/footage" method="get" className="rounded-2xl border border-white/[0.07] bg-card/60 p-3">
        <div className="flex flex-col gap-2 sm:flex-row">
          <div className="relative flex-1">
            <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
            <Input
              name="q"
              defaultValue={query.q}
              maxLength={200}
              placeholder="Search by meaning, e.g. “person talking about saving money”"
              className="border-white/10 bg-white/[0.03] pl-9"
              aria-label="Search footage"
            />
          </div>
          <select
            name="orientation"
            defaultValue={query.orientation}
            aria-label="Orientation"
            className="h-8 rounded-lg border border-white/10 bg-white/[0.03] px-2.5 text-sm text-zinc-200 outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50"
          >
            <option value="" className="bg-zinc-900">
              All orientations
            </option>
            <option value="portrait" className="bg-zinc-900">
              Portrait
            </option>
            <option value="landscape" className="bg-zinc-900">
              Landscape
            </option>
            <option value="square" className="bg-zinc-900">
              Square
            </option>
          </select>
          <Button type="submit" variant="secondary" className="h-8 gap-1.5 px-3">
            <Search className="size-3.5" /> Search
          </Button>
          {hasFilters && (
            <Button asChild variant="ghost" className="h-8 px-2.5">
              <Link href="/footage">Clear</Link>
            </Button>
          )}
        </div>
        {query.q && searchSemantic !== null && (
          <p className="mt-2 px-1 text-[11px] text-muted-foreground">
            {searchSemantic
              ? "Results are ranked by meaning using the clip transcripts and metadata."
              : "Semantic search is unavailable, so results match the file name, title, description and tags."}
          </p>
        )}
      </form>

      {initialError && (
        <div className="flex items-start gap-3 rounded-xl border border-red-400/20 bg-red-500/[0.07] px-4 py-3 text-sm">
          <CircleAlert className="mt-0.5 size-4 shrink-0 text-red-300" />
          <div className="space-y-1">
            <p className="font-medium text-red-100">Could not load footage</p>
            <p className="text-xs leading-relaxed text-red-200/80">{initialError}</p>
          </div>
        </div>
      )}

      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-sm text-muted-foreground">
          {query.q ? (
            <>
              {total} {total === 1 ? "result" : "results"} for{" "}
              <span className="text-zinc-200">“{query.q}”</span>
            </>
          ) : (
            <>
              {total} {total === 1 ? "clip" : "clips"} in this project
            </>
          )}
        </p>
        {(activeProcessing || uploading) && (
          <span className="inline-flex items-center gap-1.5 text-xs text-sky-300">
            <Loader2 className="size-3.5 animate-spin" /> Processing clips…
          </span>
        )}
      </div>

      {assets.length === 0 && !initialError ? (
        <div className="relative overflow-hidden rounded-2xl border border-dashed border-white/[0.1] bg-card/50 px-6 py-14 text-center">
          <div className="pointer-events-none absolute left-1/2 top-0 h-40 w-[420px] -translate-x-1/2 rounded-full bg-violet-600/10 blur-3xl" />
          <div className="relative mx-auto flex max-w-sm flex-col items-center gap-3">
            <div className="grid size-12 place-items-center rounded-2xl border border-white/[0.08] bg-white/[0.03] text-violet-300">
              {query.q ? <Search className="size-5" /> : <Film className="size-5" />}
            </div>
            <div className="space-y-1.5">
              <h2 className="text-base font-medium text-zinc-100">
                {query.q ? "No matching clips" : "No footage yet"}
              </h2>
              <p className="text-sm leading-relaxed text-muted-foreground">
                {query.q
                  ? "Try a different phrase, or clear the search to see every clip."
                  : "Upload a video or import a Google Drive folder. New clips appear here with their processing status."}
              </p>
            </div>
            {query.q && (
              <Button asChild variant="outline" size="sm" className="h-8 border-white/10 bg-white/[0.03]">
                <Link href="/footage">Clear search</Link>
              </Button>
            )}
          </div>
        </div>
      ) : (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3 2xl:grid-cols-4">
          {assets.map((asset) => (
            <AssetCard
              key={asset.id}
              asset={asset}
              query={query.q}
              busy={busyId === asset.id}
              onPreview={openPreview}
              onReprocess={(target) => void handleReprocess(target)}
              onRetry={(target) => void handleRetry(target)}
              onDelete={setDeleteCandidate}
            />
          ))}
        </div>
      )}

      <Dialog
        open={previewAsset !== null}
        onOpenChange={(open) => {
          if (!open) closePreview();
        }}
      >
        <DialogContent className="max-h-[92vh] gap-0 overflow-y-auto p-0 sm:max-w-4xl">
          {previewAsset && previewDisplay && (
            <>
              <DialogHeader className="border-b border-white/[0.06] px-5 py-4 pr-12">
                <div className="flex flex-wrap items-center gap-2">
                  <DialogTitle className="truncate text-base">
                    {assetName(previewDisplay)}
                  </DialogTitle>
                  <Badge
                    className={cn(
                      "shrink-0",
                      statusMeta(previewDisplay).className,
                    )}
                  >
                    {statusMeta(previewDisplay).label}
                  </Badge>
                </div>
                <DialogDescription className="truncate text-xs">
                  {previewDisplay.filename}
                </DialogDescription>
              </DialogHeader>

              <div className="bg-black">
                {previewDisplay.proxy_storage_key ? (
                  <video
                    key={previewDisplay.id}
                    className="mx-auto max-h-[50vh] w-full"
                    controls
                    playsInline
                    preload="metadata"
                    poster={
                      previewDisplay.thumbnail_storage_key
                        ? `/api/footage/${previewDisplay.id}/thumbnail`
                        : undefined
                    }
                    src={`/api/footage/${previewDisplay.id}/proxy`}
                  />
                ) : (
                  <div className="flex h-56 flex-col items-center justify-center gap-2 text-sm text-zinc-400">
                    {previewDisplay.status === "failed" ? (
                      <CircleAlert className="size-6 text-red-300" />
                    ) : (
                      <Loader2 className="size-6 animate-spin text-sky-300" />
                    )}
                    <span>
                      {previewDisplay.status === "failed"
                        ? "Processing failed. Preview is not available."
                        : "Preview video is not ready yet."}
                    </span>
                  </div>
                )}
              </div>

              <div className="space-y-4 px-5 py-4">
                {previewDisplay.status === "failed" &&
                  previewDisplay.processing_error && (
                    <p className="rounded-lg border border-red-400/20 bg-red-500/[0.07] px-3 py-2 text-xs leading-relaxed text-red-200">
                      {previewDisplay.processing_error}
                    </p>
                  )}

                <dl className="grid grid-cols-2 gap-3 text-xs sm:grid-cols-4">
                  <Info
                    label="Duration"
                    value={
                      previewDisplay.duration_seconds !== null
                        ? formatDuration(previewDisplay.duration_seconds)
                        : "—"
                    }
                  />
                  <Info
                    label="Resolution"
                    value={
                      previewDisplay.width && previewDisplay.height
                        ? `${previewDisplay.width} × ${previewDisplay.height}`
                        : "—"
                    }
                  />
                  <Info
                    label="Orientation"
                    value={
                      previewDisplay.orientation === "unknown"
                        ? "—"
                        : previewDisplay.orientation
                    }
                  />
                  <Info
                    label="Size"
                    value={
                      previewDisplay.size_bytes !== null
                        ? formatBytes(previewDisplay.size_bytes)
                        : "—"
                    }
                  />
                  <Info
                    label="Frame rate"
                    value={
                      previewDisplay.fps !== null
                        ? `${Math.round(previewDisplay.fps * 100) / 100} fps`
                        : "—"
                    }
                  />
                  <Info
                    label="Source"
                    value={
                      previewDisplay.source_type === "google_drive"
                        ? "Google Drive"
                        : previewDisplay.source_type === "clip"
                          ? previewDisplay.tags.includes("cleaned")
                            ? "Cleaned clip"
                            : "Clip"
                          : "Upload"
                    }
                  />
                  <Info label="Category" value={previewDisplay.category ?? "—"} />
                  <Info label="Language" value={previewDisplay.language ?? "—"} />
                </dl>

                {previewDisplay.description && (
                  <p className="text-sm leading-relaxed text-zinc-300">
                    {previewDisplay.description}
                  </p>
                )}

                {previewDisplay.status === "ready" && (
                  <CleanupPanel
                    footageId={previewDisplay.id}
                    onApplied={() => {
                      closePreview();
                      router.refresh();
                    }}
                  />
                )}

                {detailsLoading && (
                  <div className="flex items-center gap-2 text-xs text-muted-foreground">
                    <Loader2 className="size-3.5 animate-spin" /> Loading scenes and
                    transcript…
                  </div>
                )}
                {detailsError && <p className="text-xs text-red-300">{detailsError}</p>}

                {details && (
                  <>
                    <section className="space-y-2">
                      <h3 className="text-xs font-medium uppercase tracking-wider text-muted-foreground">
                        Transcript
                      </h3>
                      {details.transcript.text ? (
                        <div className="max-h-44 overflow-y-auto rounded-lg border border-white/[0.06] bg-white/[0.02] p-3 text-sm leading-relaxed text-zinc-300">
                          {details.transcript.text}
                        </div>
                      ) : (
                        <p className="text-xs leading-relaxed text-muted-foreground">
                          {transcriptionNote}
                        </p>
                      )}
                    </section>

                    <section className="space-y-2">
                      <h3 className="text-xs font-medium uppercase tracking-wider text-muted-foreground">
                        Scenes · {details.scenes.length}
                      </h3>
                      {details.scenes.length === 0 ? (
                        <p className="text-xs text-muted-foreground">
                          No scenes have been detected for this clip.
                        </p>
                      ) : (
                        <ul className="max-h-44 space-y-1.5 overflow-y-auto pr-1">
                          {details.scenes.map((scene, index) => {
                            const extra = [
                              scene.description,
                              scene.shot_type,
                              scene.camera_motion,
                            ].filter(Boolean);
                            return (
                              <li
                                key={scene.id}
                                className="flex items-start gap-2.5 rounded-lg border border-white/[0.06] bg-white/[0.02] px-3 py-2 text-xs"
                              >
                                <span className="mt-px grid size-5 shrink-0 place-items-center rounded bg-white/[0.06] text-[11px] font-medium text-zinc-300">
                                  {index + 1}
                                </span>
                                <div className="min-w-0">
                                  <p className="font-medium text-zinc-200">
                                    {formatDuration(scene.start_seconds)} –{" "}
                                    {formatDuration(scene.end_seconds)}
                                  </p>
                                  {extra.length > 0 && (
                                    <p className="mt-0.5 text-muted-foreground">
                                      {extra.join(" · ")}
                                    </p>
                                  )}
                                </div>
                              </li>
                            );
                          })}
                        </ul>
                      )}
                    </section>
                  </>
                )}
              </div>

              <DialogFooter className="border-t border-white/[0.06] px-5 py-3">
                {previewDisplay.status === "failed" && (
                  <Button
                    variant="outline"
                    size="sm"
                    className="h-8 gap-1.5 border-white/10 bg-white/[0.03]"
                    disabled={busyId !== null}
                    onClick={() => {
                      const target = previewDisplay;
                      closePreview();
                      void (target.job ? handleRetry(target) : handleReprocess(target));
                    }}
                  >
                    <RefreshCw className="size-3.5" />{" "}
                    {previewDisplay.job ? "Retry" : "Reprocess"}
                  </Button>
                )}
                <Button
                  variant="outline"
                  size="sm"
                  className="h-8 gap-1.5 border-white/[0.08] bg-white/[0.03]"
                  disabled={busyId !== null}
                  onClick={() => {
                    const target = previewDisplay;
                    closePreview();
                    void handleReprocess(target);
                  }}
                >
                  <RefreshCw className="size-3.5" /> Reprocess
                </Button>
                <Button
                  variant="destructive"
                  size="sm"
                  className="h-8 gap-1.5"
                  onClick={() => {
                    const target = previewDisplay;
                    closePreview();
                    setDeleteCandidate(target);
                  }}
                >
                  <Trash2 className="size-3.5" /> Delete
                </Button>
              </DialogFooter>
            </>
          )}
        </DialogContent>
      </Dialog>

      <AlertDialog
        open={deleteCandidate !== null}
        onOpenChange={(open) => {
          if (!open && !deleting) setDeleteCandidate(null);
        }}
      >
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>
              Delete “{deleteCandidate ? assetName(deleteCandidate) : "footage"}”?
            </AlertDialogTitle>
            <AlertDialogDescription>
              This removes the video, preview file, thumbnails, transcript and
              search index for this clip. This action cannot be undone.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel disabled={deleting}>Cancel</AlertDialogCancel>
            <Button
              variant="destructive"
              className="h-8 gap-1.5"
              onClick={() => void confirmDelete()}
              disabled={deleting}
            >
              {deleting && <Loader2 className="size-3.5 animate-spin" />}
              Delete footage
            </Button>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}
