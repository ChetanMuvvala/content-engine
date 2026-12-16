"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { toast } from "sonner";
import {
  CheckCircle2,
  CircleAlert,
  Clapperboard,
  Layers,
  Loader2,
  Play,
  RefreshCw,
  Sparkles,
  Trash2,
  Upload,
  X,
} from "lucide-react";
import { BlueprintPanel } from "@/components/references/blueprint-panel";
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
import {
  analyzeReference,
  completeReferenceUpload,
  createReferenceUpload,
  deleteReference,
  getReferenceBlueprint,
  retryReferenceJob,
} from "@/lib/actions/references";
import type {
  EditBlueprint,
  FeaturesHealth,
  JobBrief,
  ReferenceVideo,
} from "@/lib/api/types";
import { cn } from "@/lib/utils";

const ALLOWED_EXTENSIONS = [".mp4", ".mov", ".webm", ".mkv", ".m4v"];
const MAX_UPLOAD_BYTES = 2 * 1024 * 1024 * 1024;

interface UploadItem {
  id: string;
  name: string;
  size: number;
  progress: number;
  status: "uploading" | "completing" | "queued" | "error";
  error?: string;
}

interface ReferencesViewProps {
  projectId: string;
  projectName: string;
  references: ReferenceVideo[];
  total: number;
  features: FeaturesHealth | null;
  initialError: string | null;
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

function referenceTitle(reference: ReferenceVideo): string {
  return reference.title || `Reference ${reference.id.slice(0, 8)}`;
}

function referenceFilename(reference: ReferenceVideo): string {
  const filename = reference.metadata?.filename;
  return typeof filename === "string" && filename ? filename : referenceTitle(reference);
}

function analyzeJobFor(reference: ReferenceVideo): JobBrief | null {
  if (reference.job && reference.job.kind === "analyze_reference") {
    return reference.job;
  }
  return null;
}

function isJobActive(job: JobBrief | null | undefined): boolean {
  return job !== null && job !== undefined && (job.status === "queued" || job.status === "running");
}

function isExternalLink(reference: ReferenceVideo): boolean {
  return reference.platform === "youtube" && !reference.original_storage_key;
}

interface StatusMeta {
  label: string;
  className: string;
  active: boolean;
  failed: boolean;
}

function statusMeta(reference: ReferenceVideo): StatusMeta {
  if (isExternalLink(reference)) {
    return {
      label: "YouTube link",
      className: "border-violet-400/25 bg-violet-500/15 text-violet-200",
      active: false,
      failed: false,
    };
  }
  const job = analyzeJobFor(reference);
  if (isJobActive(job)) {
    return {
      label: `Analyzing ${job?.progress ?? 0}%`,
      className: "border-sky-400/25 bg-sky-500/20 text-sky-100",
      active: true,
      failed: false,
    };
  }
  if (reference.analysis_status === "ready") {
    return {
      label: "Analyzed",
      className: "border-emerald-400/25 bg-emerald-500/20 text-emerald-200",
      active: false,
      failed: false,
    };
  }
  if (reference.analysis_status === "failed" || job?.status === "failed") {
    return {
      label: "Analysis failed",
      className: "border-red-400/25 bg-red-500/20 text-red-200",
      active: false,
      failed: true,
    };
  }
  if (reference.analysis_status === "processing") {
    return {
      label: "Analyzing…",
      className: "border-sky-400/25 bg-sky-500/20 text-sky-100",
      active: true,
      failed: false,
    };
  }
  return {
    label: "Ready to analyze",
    className: "border-amber-400/25 bg-amber-500/20 text-amber-100",
    active: false,
    failed: false,
  };
}

interface ReferenceCardProps {
  reference: ReferenceVideo;
  selected: boolean;
  busy: boolean;
  onSelect: () => void;
  onAnalyze: () => void;
}

function ReferenceCard({ reference, selected, busy, onSelect, onAnalyze }: ReferenceCardProps) {
  const status = statusMeta(reference);
  const title = referenceTitle(reference);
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
        aria-pressed={selected}
        className="flex w-full cursor-pointer items-start gap-3 text-left"
      >
        <span className="relative block h-12 w-20 shrink-0 overflow-hidden rounded-md bg-black/40">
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
              <Clapperboard className="size-4 text-zinc-700" />
            </span>
          )}
        </span>
        <span className="min-w-0 flex-1">
          <span className="block truncate text-sm font-medium text-zinc-100">{title}</span>
          <span className="mt-0.5 block truncate text-[11px] text-muted-foreground">
            {isExternalLink(reference)
              ? "YouTube link · upload a file to analyze"
              : `${formatDuration(reference.duration_seconds)}${
                  reference.orientation !== "unknown" ? ` · ${reference.orientation}` : ""
                }${
                  reference.latest_blueprint
                    ? ` · blueprint v${reference.latest_blueprint.version}`
                    : ""
                }`}
          </span>
          <span
            className={cn(
              "mt-1.5 inline-flex items-center gap-1.5 text-[11px]",
              status.failed
                ? "text-red-300"
                : status.active
                  ? "text-sky-300"
                  : status.label === "Analyzed"
                    ? "text-emerald-300/90"
                    : "text-zinc-400",
            )}
          >
            {status.active && <Loader2 className="size-3 animate-spin" />}
            {status.failed && <CircleAlert className="size-3" />}
            {status.label === "Analyzed" && <CheckCircle2 className="size-3" />}
            {status.label}
          </span>
        </span>
      </button>
      <div className="mt-2.5 flex items-center justify-end gap-2">
        <Button
          size="sm"
          variant="secondary"
          className="h-7 shrink-0 gap-1.5"
          disabled={status.active || busy || isExternalLink(reference)}
          title={
            isExternalLink(reference)
              ? "Upload the video file to analyze a YouTube link."
              : undefined
          }
          onClick={onAnalyze}
        >
          {status.active ? (
            <Loader2 className="size-3.5 animate-spin" />
          ) : (
            <Sparkles className="size-3.5" />
          )}
          {status.active
            ? "Analyzing…"
            : isExternalLink(reference)
              ? "Link only"
              : reference.latest_blueprint
                ? "Analyze again"
                : "Analyze"}
        </Button>
      </div>
    </Card>
  );
}

export function ReferencesView({
  projectId,
  projectName,
  references,
  total,
  features,
  initialError,
}: ReferencesViewProps) {
  const router = useRouter();
  const fileInputRef = useRef<HTMLInputElement>(null);
  const dragDepth = useRef(0);

  const [uploads, setUploads] = useState<UploadItem[]>([]);
  const [dragOver, setDragOver] = useState(false);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [busyKey, setBusyKey] = useState<string | null>(null);
  const [previewReference, setPreviewReference] = useState<ReferenceVideo | null>(null);
  const [deleteCandidate, setDeleteCandidate] = useState<ReferenceVideo | null>(null);
  const [deleting, setDeleting] = useState(false);

  const [loadedBlueprint, setLoadedBlueprint] = useState<{
    key: string;
    blueprint: EditBlueprint | null;
    error: string | null;
  } | null>(null);
  const [blueprintNonce, setBlueprintNonce] = useState(0);

  const storageReady = features === null || features.storage.status === "configured";
  const aiReady = features === null || features.ai.status === "configured";
  const uploading = uploads.some(
    (item) => item.status === "uploading" || item.status === "completing",
  );
  const activeWork =
    uploading ||
    references.some((reference) => {
      const status = statusMeta(reference);
      return status.active;
    });

  const selected =
    references.find((reference) => reference.id === selectedId) ?? references[0] ?? null;
  const selectedRefId = selected?.id ?? null;
  const selectedBlueprintId = selected?.latest_blueprint?.id ?? null;

  useEffect(() => {
    if (!activeWork) return;
    const interval = setInterval(() => router.refresh(), 3000);
    return () => clearInterval(interval);
  }, [activeWork, router]);

  const requestedBlueprintKey =
    selectedRefId && selectedBlueprintId
      ? `${selectedRefId}:${selectedBlueprintId}:${blueprintNonce}`
      : null;

  useEffect(() => {
    if (!selectedRefId || !requestedBlueprintKey) return;
    let cancelled = false;
    (async () => {
      const result = await getReferenceBlueprint(selectedRefId);
      if (cancelled) return;
      setLoadedBlueprint({
        key: requestedBlueprintKey,
        blueprint: result.ok ? result.data : null,
        error: result.ok ? null : result.error,
      });
    })();
    return () => {
      cancelled = true;
    };
  }, [selectedRefId, requestedBlueprintKey]);

  const currentBlueprintResult =
    requestedBlueprintKey && loadedBlueprint?.key === requestedBlueprintKey
      ? loadedBlueprint
      : null;
  const blueprintLoading = requestedBlueprintKey !== null && currentBlueprintResult === null;
  const blueprintError = currentBlueprintResult?.error ?? null;
  const activeBlueprint =
    currentBlueprintResult?.blueprint &&
    selected &&
    currentBlueprintResult.blueprint.reference_video_id === selected.id &&
    currentBlueprintResult.blueprint.id === selected.latest_blueprint?.id
      ? currentBlueprintResult.blueprint
      : null;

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

    const created = await createReferenceUpload({
      projectId,
      filename: file.name,
      sizeBytes: file.size,
      mimeType: file.type || undefined,
    });
    if (!created.ok) {
      patchUpload(id, { status: "error", error: created.error });
      return;
    }

    const { reference, upload } = created.data;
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
      const completed = await completeReferenceUpload(reference.id);
      if (!completed.ok) {
        throw new Error(completed.error);
      }
      finished = true;
      patchUpload(id, { status: "queued", progress: 100 });
      setSelectedId(reference.id);
      toast.success(`${file.name} uploaded. Click Analyze to build the blueprint.`);
      router.refresh();
    } catch (error) {
      const message = error instanceof Error ? error.message : "The upload failed.";
      patchUpload(id, { status: "error", error: message });
      if (!finished) {
        await deleteReference(reference.id);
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

  async function handleAnalyze(reference: ReferenceVideo) {
    const key = `analyze:${reference.id}`;
    setBusyKey(key);
    const result = await analyzeReference(reference.id);
    setBusyKey(null);
    if (!result.ok) {
      toast.error(result.error);
      return;
    }
    toast.success(
      reference.latest_blueprint
        ? "Re-analysis started. A new blueprint version appears when it finishes."
        : "Analysis started. This can take a moment.",
    );
    router.refresh();
  }

  async function handleRetryJob(job: JobBrief) {
    const key = `retry:${job.id}`;
    setBusyKey(key);
    const result = await retryReferenceJob(job.id);
    setBusyKey(null);
    if (!result.ok) {
      toast.error(result.error);
      return;
    }
    toast.success("Analysis queued again.");
    router.refresh();
  }

  async function confirmDelete() {
    if (!deleteCandidate) return;
    setDeleting(true);
    const target = deleteCandidate;
    const result = await deleteReference(target.id);
    setDeleting(false);
    if (!result.ok) {
      toast.error(result.error);
      return;
    }
    setDeleteCandidate(null);
    if (selectedId === target.id) setSelectedId(null);
    if (previewReference?.id === target.id) setPreviewReference(null);
    toast.success("Reference video deleted.");
    router.refresh();
  }

  const status = selected ? statusMeta(selected) : null;
  const selectedJob = selected ? analyzeJobFor(selected) : null;
  const selectedExternal = selected ? isExternalLink(selected) : false;
  const showEmpty = references.length === 0;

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
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="flex items-start gap-3">
          <div className="grid size-10 shrink-0 place-items-center rounded-xl border border-violet-400/20 bg-violet-500/10 text-violet-300">
            <Clapperboard className="size-5" />
          </div>
          <div className="min-w-0">
            <h1 className="text-2xl font-semibold tracking-tight text-zinc-50">References</h1>
            <p className="mt-1 max-w-2xl text-sm leading-relaxed text-muted-foreground">
              Upload a reference video you own or have rights to use. The worker
              finds cuts, measures framing, motion and audio, reads on-screen text
              and turns the edit into a reusable blueprint.
            </p>
            <p className="mt-1 text-xs text-muted-foreground/80">
              Project · {projectName} · {total} {total === 1 ? "reference" : "references"}
            </p>
          </div>
        </div>
      </div>

      {!aiReady && features && (
        <div className="flex items-start gap-3 rounded-xl border border-amber-400/20 bg-amber-500/[0.06] px-4 py-3 text-sm">
          <CircleAlert className="mt-0.5 size-4 shrink-0 text-amber-300" />
          <div className="space-y-1">
            <p className="font-medium text-amber-100">Reference analysis needs Gemini</p>
            <p className="text-xs leading-relaxed text-amber-200/80">
              {features.ai.detail ||
                "Set GEMINI_API_KEY in backend/.env and restart the backend to turn on reference analysis."}
            </p>
          </div>
        </div>
      )}

      {!storageReady && features && (
        <div className="flex items-start gap-3 rounded-xl border border-red-400/20 bg-red-500/[0.07] px-4 py-3 text-sm">
          <CircleAlert className="mt-0.5 size-4 shrink-0 text-red-300" />
          <div className="space-y-1">
            <p className="font-medium text-red-100">File storage is not configured</p>
            <p className="text-xs leading-relaxed text-red-200/80">
              {features.storage.detail ||
                "Add SUPABASE_URL, SUPABASE_SECRET_KEY and SUPABASE_STORAGE_BUCKET to the backend environment to allow uploads."}
            </p>
          </div>
        </div>
      )}

      {initialError && (
        <div className="flex items-start gap-3 rounded-xl border border-red-400/20 bg-red-500/[0.07] px-4 py-3 text-sm">
          <CircleAlert className="mt-0.5 size-4 shrink-0 text-red-300" />
          <div className="space-y-1">
            <p className="font-medium text-red-100">Could not load reference videos</p>
            <p className="text-xs leading-relaxed text-red-200/80">{initialError}</p>
          </div>
        </div>
      )}

      <div className="grid gap-5 lg:grid-cols-[minmax(0,330px)_minmax(0,1fr)]">
        <aside className="min-w-0 space-y-3">
          <div
            className={cn(
              "relative overflow-hidden rounded-2xl border border-dashed px-4 py-4 transition-colors",
              dragOver
                ? "border-violet-400/60 bg-violet-500/[0.08]"
                : "border-white/[0.12] bg-card/50",
            )}
          >
            <div className="flex items-start gap-3">
              <div className="grid size-9 shrink-0 place-items-center rounded-xl border border-white/[0.08] bg-white/[0.03] text-violet-300">
                <Upload className="size-4" />
              </div>
              <div className="min-w-0 flex-1">
                <h2 className="text-sm font-medium text-zinc-100">
                  {dragOver ? "Drop a video to upload" : "Upload a reference video"}
                </h2>
                <p className="mt-0.5 text-[11px] leading-relaxed text-muted-foreground">
                  MP4, MOV, WebM, MKV or M4V, up to 2 GB. Use a video you own or
                  have rights to analyze.
                </p>
              </div>
            </div>
            <Button
              className="mt-3 h-8 w-full gap-1.5 bg-zinc-50 px-3 text-zinc-950 hover:bg-zinc-200"
              onClick={() => fileInputRef.current?.click()}
              disabled={!storageReady || uploading}
            >
              {uploading ? (
                <Loader2 className="size-4 animate-spin" />
              ) : (
                <Upload className="size-4" />
              )}
              Choose video
            </Button>
            <input
              ref={fileInputRef}
              type="file"
              accept=".mp4,.mov,.webm,.mkv,.m4v,video/mp4,video/quicktime,video/webm,video/x-matroska"
              className="hidden"
              onChange={(event) => {
                const files = Array.from(event.target.files ?? []);
                event.target.value = "";
                if (files.length > 0) void uploadFiles(files);
              }}
            />
          </div>

          {uploads.length > 0 && (
            <div className="rounded-2xl border border-white/[0.07] bg-card/60 p-3">
              <div className="mb-2 flex items-center justify-between">
                <h3 className="text-xs font-medium text-zinc-100">Uploads</h3>
                {uploads.some((item) => item.status === "queued" || item.status === "error") && (
                  <button
                    type="button"
                    className="cursor-pointer text-[11px] text-muted-foreground hover:text-zinc-300"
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
                  </button>
                )}
              </div>
              <ul className="space-y-2">
                {uploads.map((item) => {
                  const statusText =
                    item.status === "uploading"
                      ? `Uploading ${item.progress}%`
                      : item.status === "completing"
                        ? "Finishing upload…"
                        : item.status === "queued"
                          ? "Uploaded. Click Analyze."
                          : (item.error ?? "Upload failed.");
                  return (
                    <li key={item.id} className="flex items-start gap-2.5">
                      <div className="mt-0.5 grid size-6 shrink-0 place-items-center rounded-lg border border-white/[0.06] bg-white/[0.03]">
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
                          <p className="truncate text-[11px] font-medium text-zinc-200">
                            {item.name}{" "}
                            <span className="font-normal text-muted-foreground">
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
                              <X className="size-3" />
                            </button>
                          )}
                        </div>
                        {(item.status === "uploading" || item.status === "completing") && (
                          <div className="mt-1 h-1 w-full overflow-hidden rounded-full bg-white/[0.06]">
                            <div
                              className="h-full rounded-full bg-violet-400 transition-all"
                              style={{ width: `${item.progress}%` }}
                            />
                          </div>
                        )}
                        <p
                          className={cn(
                            "mt-0.5 text-[10px]",
                            item.status === "error" ? "text-red-300" : "text-muted-foreground",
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

          <div className="flex items-center justify-between px-1">
            <h2 className="text-xs font-medium uppercase tracking-wider text-muted-foreground">
              Reference videos
            </h2>
            <span className="text-[11px] text-muted-foreground">{references.length}</span>
          </div>
          <div className="space-y-2.5">
            {references.map((reference) => (
              <ReferenceCard
                key={reference.id}
                reference={reference}
                selected={selected?.id === reference.id}
                busy={busyKey !== null}
                onSelect={() => setSelectedId(reference.id)}
                onAnalyze={() => void handleAnalyze(reference)}
              />
            ))}
          </div>
        </aside>

        <section className="min-w-0 space-y-4">
          {!selected ? (
            <div className="relative overflow-hidden rounded-2xl border border-dashed border-white/[0.1] bg-card/50 px-6 py-14 text-center">
              <div className="pointer-events-none absolute left-1/2 top-0 h-40 w-[420px] -translate-x-1/2 rounded-full bg-violet-600/10 blur-3xl" />
              <div className="relative mx-auto flex max-w-md flex-col items-center gap-3">
                <div className="grid size-12 place-items-center rounded-2xl border border-white/[0.08] bg-white/[0.03] text-violet-300">
                  <Clapperboard className="size-5" />
                </div>
                <div className="space-y-1.5">
                  <h2 className="text-base font-medium text-zinc-100">
                    {showEmpty ? "No reference videos yet" : "Select a reference video"}
                  </h2>
                  <p className="text-sm leading-relaxed text-muted-foreground">
                    Upload a reference video you own. Analysis measures the real
                    cuts, framing, camera motion, on-screen text and audio, then
                    Gemini describes the story roles and replacement needs.
                  </p>
                </div>
              </div>
            </div>
          ) : (
            <>
              <Card className="gap-0 border-white/[0.07] bg-card/60 p-4">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <h2 className="text-base font-medium text-zinc-100">
                        {referenceTitle(selected)}
                      </h2>
                      {status && (
                        <Badge className={cn("border", status.className)}>
                          {status.active && <Loader2 className="size-3 animate-spin" />}
                          {status.label}
                        </Badge>
                      )}
                      {selected.duration_seconds !== null && (
                        <Badge
                          variant="secondary"
                          className="bg-white/[0.06] text-[11px] text-zinc-300"
                        >
                          {formatDuration(selected.duration_seconds)}
                        </Badge>
                      )}
                      {selected.width && selected.height && (
                        <Badge
                          variant="secondary"
                          className="bg-white/[0.06] text-[11px] text-zinc-300"
                        >
                          {selected.width} × {selected.height}
                        </Badge>
                      )}
                      {selected.orientation !== "unknown" && (
                        <Badge
                          variant="secondary"
                          className="bg-white/[0.06] text-[11px] capitalize text-zinc-300"
                        >
                          {selected.orientation}
                        </Badge>
                      )}
                    </div>
                    <p className="mt-0.5 truncate text-xs text-muted-foreground">
                      {referenceFilename(selected)}
                      {selected.size_bytes !== null
                        ? ` · ${formatBytes(selected.size_bytes)}`
                        : ""}
                    </p>
                  </div>
                  <div className="flex flex-wrap items-center gap-1.5">
                    {selected.proxy_storage_key && (
                      <Button
                        size="sm"
                        variant="outline"
                        className="h-8 gap-1.5 border-white/10 bg-white/[0.03]"
                        onClick={() => setPreviewReference(selected)}
                      >
                        <Play className="size-3.5" /> Preview
                      </Button>
                    )}
                    <Button
                      size="sm"
                      className="h-8 gap-1.5 bg-zinc-50 text-zinc-950 hover:bg-zinc-200"
                      disabled={status?.active || busyKey !== null || selectedExternal}
                      onClick={() => void handleAnalyze(selected)}
                    >
                      {status?.active ? (
                        <Loader2 className="size-3.5 animate-spin" />
                      ) : (
                        <Sparkles className="size-3.5" />
                      )}
                      {status?.active
                        ? `Analyzing ${selectedJob?.progress ?? 0}%`
                        : selectedExternal
                          ? "Link only"
                          : selected.latest_blueprint
                            ? "Analyze again"
                            : "Analyze"}
                    </Button>
                    <Button
                      size="icon-sm"
                      variant="ghost"
                      aria-label={`Delete ${referenceTitle(selected)}`}
                      title="Delete reference video"
                      disabled={busyKey !== null}
                      onClick={() => setDeleteCandidate(selected)}
                    >
                      <Trash2 className="size-4 text-zinc-500" />
                    </Button>
                  </div>
                </div>

                {status?.active && (
                  <div className="mt-3 space-y-1.5">
                    <p className="text-xs text-sky-300">
                      {selectedJob?.status === "queued"
                        ? "Analysis is queued…"
                        : "Finding cuts, measuring frames and audio, and asking Gemini for the story roles…"}
                    </p>
                    <div className="h-1.5 overflow-hidden rounded bg-white/[0.06]">
                      <div
                        className="h-full bg-sky-400 transition-all"
                        style={{ width: `${selectedJob?.progress ?? 5}%` }}
                      />
                    </div>
                  </div>
                )}

                {status?.failed && !status.active && (
                  <div className="mt-3 flex flex-wrap items-center gap-2 rounded-lg border border-red-400/20 bg-red-500/[0.07] px-3 py-2">
                    <p className="flex min-w-0 flex-1 items-start gap-2 text-xs leading-relaxed text-red-200">
                      <CircleAlert className="mt-0.5 size-3.5 shrink-0" />
                      <span>
                        {selected.analysis_error ||
                          selectedJob?.error ||
                          "Reference analysis failed."}
                      </span>
                    </p>
                    {selectedJob && selectedJob.status === "failed" && (
                      <Button
                        size="sm"
                        variant="outline"
                        className="h-7 gap-1.5 border-white/10 bg-white/[0.03]"
                        disabled={busyKey !== null}
                        onClick={() => void handleRetryJob(selectedJob)}
                      >
                        <RefreshCw
                          className={cn(
                            "size-3.5",
                            busyKey === `retry:${selectedJob.id}` && "animate-spin",
                          )}
                        />{" "}
                        Retry
                      </Button>
                    )}
                  </div>
                )}

                {selectedExternal && !status?.active && (
                  <p className="mt-3 text-xs leading-relaxed text-amber-200/85">
                    This is a YouTube link saved from Research. YouTube does not
                    provide video downloads. Upload a video file you own to
                    analyze its edit and build a blueprint.
                  </p>
                )}

                {status?.active && selected.latest_blueprint && (
                  <p className="mt-2 text-xs text-sky-300/90">
                    A new analysis is running. The current blueprint stays visible
                    until the new version is ready.
                  </p>
                )}

                {!selected.latest_blueprint && !status?.active && !status?.failed && !selectedExternal && (
                  <p className="mt-3 text-xs leading-relaxed text-muted-foreground">
                    Upload complete. Click Analyze to find cuts, measure framing,
                    camera motion and audio, read on-screen text and build an
                    editing blueprint.
                  </p>
                )}
              </Card>

              {selected.latest_blueprint ? (
                blueprintLoading ? (
                  <Card className="flex items-center gap-3 border-white/[0.07] bg-card/40 p-4 text-sm text-sky-200">
                    <Loader2 className="size-4 animate-spin" /> Loading blueprint…
                  </Card>
                ) : blueprintError ? (
                  <div className="flex flex-wrap items-center gap-2 rounded-xl border border-red-400/20 bg-red-500/[0.07] px-4 py-3 text-xs text-red-200">
                    <p className="flex min-w-0 flex-1 items-start gap-2 leading-relaxed">
                      <CircleAlert className="mt-0.5 size-3.5 shrink-0" />
                      <span>{blueprintError}</span>
                    </p>
                    <Button
                      size="sm"
                      variant="outline"
                      className="h-7 gap-1.5 border-white/10 bg-white/[0.03]"
                      onClick={() => setBlueprintNonce((value) => value + 1)}
                    >
                      <RefreshCw className="size-3.5" /> Try again
                    </Button>
                  </div>
                ) : activeBlueprint ? (
                  <BlueprintPanel key={activeBlueprint.id} blueprint={activeBlueprint} />
                ) : (
                  <Card className="flex items-center gap-3 border-white/[0.07] bg-card/40 p-4 text-sm text-sky-200">
                    <Loader2 className="size-4 animate-spin" /> Loading blueprint…
                  </Card>
                )
              ) : (
                <div className="rounded-2xl border border-dashed border-white/[0.1] bg-card/40 px-6 py-10 text-center">
                  <div className="mx-auto flex max-w-md flex-col items-center gap-2.5">
                    <div className="grid size-10 place-items-center rounded-xl border border-white/[0.08] bg-white/[0.03] text-violet-300">
                      <Layers className="size-4" />
                    </div>
                    <h3 className="text-sm font-medium text-zinc-100">
                      {status?.active ? "Building the blueprint" : "No blueprint yet"}
                    </h3>
                    <p className="text-xs leading-relaxed text-muted-foreground">
                      {status?.active
                        ? "The blueprint appears here when analysis finishes: shot list, pacing, framing, on-screen text, audio facts and replacement needs."
                        : "Click Analyze to build the editing blueprint. The worker detects cuts, measures framing, camera motion, zoom, color palette, loudness and tempo, transcribes speech, reads on-screen text and adds story roles with Gemini."}
                    </p>
                    {!status?.active && (
                      <Button
                        size="sm"
                        className="mt-1 h-8 gap-1.5 bg-zinc-50 text-zinc-950 hover:bg-zinc-200"
                        disabled={status?.active || busyKey !== null || selectedExternal}
                        onClick={() => void handleAnalyze(selected)}
                      >
                        <Sparkles className="size-3.5" /> Analyze reference
                      </Button>
                    )}
                  </div>
                </div>
              )}
            </>
          )}
        </section>
      </div>

      <Dialog
        open={previewReference !== null}
        onOpenChange={(open) => {
          if (!open) setPreviewReference(null);
        }}
      >
        <DialogContent className="max-h-[92vh] gap-0 overflow-y-auto p-0 sm:max-w-3xl">
          {previewReference && (
            <>
              <DialogHeader className="border-b border-white/[0.06] px-5 py-4 pr-12">
                <DialogTitle className="truncate text-base">
                  {referenceTitle(previewReference)}
                </DialogTitle>
                <DialogDescription className="text-xs">
                  Reference video · {formatDuration(previewReference.duration_seconds)}
                </DialogDescription>
              </DialogHeader>
              <div className="bg-black">
                {previewReference.proxy_storage_key ? (
                  <video
                    key={previewReference.id}
                    className="mx-auto max-h-[60vh] w-full"
                    controls
                    playsInline
                    preload="metadata"
                    poster={
                      previewReference.thumbnail_storage_key
                        ? `/api/references/${previewReference.id}/thumbnail`
                        : undefined
                    }
                    src={`/api/references/${previewReference.id}/proxy`}
                  />
                ) : (
                  <div className="flex h-56 items-center justify-center text-sm text-zinc-400">
                    Preview video is not ready yet.
                  </div>
                )}
              </div>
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
              Delete “{deleteCandidate ? referenceTitle(deleteCandidate) : "reference"}”?
            </AlertDialogTitle>
            <AlertDialogDescription>
              This removes the reference video, its stored files and every
              blueprint version built from it. This action cannot be undone.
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
              Delete reference
            </Button>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}
