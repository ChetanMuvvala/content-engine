"use client";

import { useEffect, useRef, useState, type MouseEvent } from "react";
import Link from "next/link";
import { toast } from "sonner";
import {
  ArrowRight,
  Check,
  CircleAlert,
  Clapperboard,
  Download,
  Film,
  Loader2,
  Music2,
  Play,
  Scissors,
  Sparkles,
  Wand2,
} from "lucide-react";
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
  completeStyleSong,
  createStyleEdit,
  createStylePreview,
  createStyleSong,
  getStyleEdit,
  getStylePreview,
  listStyleEdits,
} from "@/lib/actions/styles";
import type {
  FootageAsset,
  StyleEdit,
  StyleFamily,
  StylePreview,
  StyleSong,
  StyleSummary,
} from "@/lib/api/types";
import { cn } from "@/lib/utils";

const FAMILY_GROUPS: Array<{
  family: StyleFamily;
  title: string;
  note: string;
}> = [
  {
    family: "talking_head",
    title: "Talking head",
    note: "A talking clip or voiceover, cut and styled.",
  },
  {
    family: "tof",
    title: "Music + beat",
    note: "Music-only edit. It needs a song you own.",
  },
];

const SONG_EXTENSIONS = [".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac"];
const MAX_SONG_BYTES = 60 * 1024 * 1024;

interface StyleMenuProps {
  projectId: string;
  styles: StyleSummary[];
  stylesError: string | null;
  footage: FootageAsset[];
  initialStyleId?: string | null;
}

function formatClock(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined || !Number.isFinite(seconds)) {
    return "—";
  }
  const total = Math.max(0, Math.round(seconds));
  const minutes = Math.floor(total / 60);
  const rest = total % 60;
  return `${minutes}:${String(rest).padStart(2, "0")}`;
}

function footageName(asset: FootageAsset): string {
  return asset.title?.trim() || asset.filename;
}

function familyLabel(family: StyleFamily): string {
  return family === "talking_head" ? "Talking head" : "Music + beat";
}

export function StyleMenu({
  projectId,
  styles,
  stylesError,
  footage,
  initialStyleId = null,
}: StyleMenuProps) {
  const [selectedFootageId, setSelectedFootageId] = useState<string>(
    footage[0]?.id ?? "",
  );
  const [selectedStyleId, setSelectedStyleId] = useState<string | null>(() =>
    initialStyleId && styles.some((style) => style.id === initialStyleId)
      ? initialStyleId
      : null,
  );
  const [detailStyle, setDetailStyle] = useState<StyleSummary | null>(null);
  const [livePreview, setLivePreview] = useState<StylePreview | null>(null);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [previewStarting, setPreviewStarting] = useState(false);
  const [song, setSong] = useState<StyleSong | null>(null);
  const [songBusy, setSongBusy] = useState(false);
  const [songError, setSongError] = useState<string | null>(null);
  const [musicWord, setMusicWord] = useState("DISCIPLINE");
  const [musicTitle, setMusicTitle] = useState("ONE DAY|TWO WHEELS");
  const [musicPlace, setMusicPlace] = useState("LISBON");
  const [edits, setEdits] = useState<StyleEdit[]>([]);
  const [activeEdit, setActiveEdit] = useState<StyleEdit | null>(null);
  const [editError, setEditError] = useState<string | null>(null);
  const [editStarting, setEditStarting] = useState(false);
  const [cutDeadSpace, setCutDeadSpace] = useState(true);
  const songInputRef = useRef<HTMLInputElement>(null);

  const selectedFootage =
    footage.find((asset) => asset.id === selectedFootageId) ?? footage[0] ?? null;
  const selectedStyle =
    styles.find((style) => style.id === selectedStyleId) ?? null;
  const isMusicStyle = selectedStyle?.family === "tof";
  const songReady = Boolean(
    song && song.status === "ready" && song.beats.length > 0,
  );
  const activePreviewId =
    livePreview &&
    (livePreview.status === "queued" || livePreview.status === "processing")
      ? livePreview.id
      : null;
  const previewBusy =
    previewStarting ||
    livePreview?.status === "queued" ||
    livePreview?.status === "processing";
  const previewFailed =
    Boolean(previewError) || livePreview?.status === "failed";
  const previewReady = livePreview?.status === "ready";
  const previewIsWide = Boolean(
    livePreview?.width &&
      livePreview?.height &&
      livePreview.width >= livePreview.height,
  );
  const previewAspect =
    livePreview?.width && livePreview?.height
      ? `${livePreview.width} / ${livePreview.height}`
      : "540 / 960";
  const activeEditId =
    activeEdit &&
    (activeEdit.status === "queued" || activeEdit.status === "processing")
      ? activeEdit.id
      : null;
  const editBusy =
    editStarting ||
    activeEdit?.status === "queued" ||
    activeEdit?.status === "processing";
  const editReady = activeEdit?.status === "ready";
  const editFailed =
    Boolean(editError) || activeEdit?.status === "failed";
  const editIsWide = Boolean(
    activeEdit?.width &&
      activeEdit?.height &&
      activeEdit.width >= activeEdit.height,
  );
  const editAspect =
    activeEdit?.width && activeEdit?.height
      ? `${activeEdit.width} / ${activeEdit.height}`
      : "1080 / 1920";
  const activeEditMeta = (activeEdit?.plan?.edit_meta ?? null) as {
    cleanup?: {
      applied?: boolean;
      cuts?: unknown[];
      removed_seconds?: number;
      original_duration_seconds?: number;
      cleaned_duration_seconds?: number;
    };
    music?: { bpm?: number | null; ducked?: boolean } | null;
  } | null;

  useEffect(() => {
    let cancelled = false;
    void (async () => {
      const result = await listStyleEdits(projectId, 10);
      if (!cancelled && result.ok) setEdits(result.data.items);
    })();
    return () => {
      cancelled = true;
    };
  }, [projectId]);

  const activeEditStatus = activeEdit?.status;
  useEffect(() => {
    if (activeEditStatus !== "ready" && activeEditStatus !== "failed") return;
    let cancelled = false;
    void (async () => {
      const result = await listStyleEdits(projectId, 10);
      if (!cancelled && result.ok) setEdits(result.data.items);
    })();
    return () => {
      cancelled = true;
    };
  }, [projectId, activeEditStatus]);

  useEffect(() => {
    if (!activeEditId) return;
    let cancelled = false;
    async function poll() {
      const result = await getStyleEdit(activeEditId as string);
      if (cancelled) return;
      if (result.ok) {
        setActiveEdit(result.data);
        if (result.data.status === "failed") {
          setEditError(result.data.error ?? "The full edit failed. Try again.");
        }
      } else {
        setEditError(result.error);
        setActiveEdit((current) =>
          current ? { ...current, status: "failed", error: result.error } : current,
        );
      }
    }
    const timer = window.setInterval(() => {
      void poll();
    }, 2000);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [activeEditId]);

  useEffect(() => {
    if (!activePreviewId) return;
    let cancelled = false;
    async function poll() {
      const result = await getStylePreview(activePreviewId as string);
      if (cancelled) return;
      if (result.ok) {
        setLivePreview(result.data);
        if (result.data.status === "failed") {
          setPreviewError(
            result.data.error ?? "The style preview failed. Try again.",
          );
        }
      } else {
        setPreviewError(result.error);
        setLivePreview((current) =>
          current ? { ...current, status: "failed", error: result.error } : current,
        );
      }
    }
    const timer = window.setInterval(() => {
      void poll();
    }, 1500);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [activePreviewId]);

  function selectStyle(styleId: string) {
    setSelectedStyleId(styleId);
    setLivePreview(null);
    setPreviewError(null);
    setSongError(null);
    setPreviewStarting(false);
    setActiveEdit(null);
    setEditError(null);
    setEditStarting(false);
  }

  function changeFootage(footageId: string) {
    setSelectedFootageId(footageId);
    setLivePreview(null);
    setPreviewError(null);
    setPreviewStarting(false);
    setActiveEdit(null);
    setEditError(null);
    setEditStarting(false);
  }

  function buildOptions(styleId: string): Record<string, string> {
    const options: Record<string, string> = {};
    if (styleId === "gym-edits") {
      const word = musicWord.trim();
      if (word) options.word = word;
    } else if (styleId === "vlog-edits") {
      const title = musicTitle.trim();
      const place = musicPlace.trim();
      if (title) options.title = title;
      if (place) options.place = place;
    }
    return options;
  }

  async function uploadSong(file: File) {
    const lower = file.name.toLowerCase();
    if (!SONG_EXTENSIONS.some((extension) => lower.endsWith(extension))) {
      setSongError("Use an MP3, WAV, M4A, AAC, OGG or FLAC song file.");
      return;
    }
    if (file.size <= 0) {
      setSongError("The song file is empty.");
      return;
    }
    if (file.size > MAX_SONG_BYTES) {
      setSongError("Songs must be 60 MB or smaller.");
      return;
    }
    setSongBusy(true);
    setSongError(null);
    setLivePreview(null);
    const created = await createStyleSong({
      filename: file.name,
      sizeBytes: file.size,
      mimeType: file.type || undefined,
    });
    if (!created.ok) {
      setSongBusy(false);
      setSongError(created.error);
      return;
    }
    const { song: createdSong, upload } = created.data;
    try {
      const response = await fetch(upload.url, {
        method: upload.method || "PUT",
        headers: upload.headers,
        body: file,
      });
      if (!response.ok) {
        throw new Error(
          response.status === 413
            ? "The song file is too large for storage."
            : `The storage upload failed (status ${response.status}).`,
        );
      }
      const completed = await completeStyleSong(createdSong.id);
      if (!completed.ok) throw new Error(completed.error);
      setSong(completed.data);
      toast.success(`${file.name} is ready. The beat was detected.`);
    } catch (error) {
      setSong(null);
      setSongError(
        error instanceof Error ? error.message : "The song upload failed.",
      );
    } finally {
      setSongBusy(false);
      if (songInputRef.current) songInputRef.current.value = "";
    }
  }

  async function startPreview() {
    if (
      !selectedStyle ||
      !selectedFootage ||
      !selectedStyle.built ||
      previewStarting ||
      (selectedStyle.family === "tof" && (!songReady || songBusy))
    ) {
      return;
    }
    setPreviewStarting(true);
    setPreviewError(null);
    const options = buildOptions(selectedStyle.id);
    const result = await createStylePreview(
      selectedStyle.id,
      selectedFootage.id,
      {
        songId: selectedStyle.family === "tof" ? song?.id : undefined,
        options: Object.keys(options).length > 0 ? options : undefined,
      },
    );
    setPreviewStarting(false);
    if (!result.ok) {
      setPreviewError(result.error);
      return;
    }
    setLivePreview(result.data.preview);
  }

  async function startFullEdit() {
    if (
      !selectedStyle ||
      !selectedFootage ||
      !selectedStyle.built ||
      editStarting ||
      (selectedStyle.family === "tof" && (!songReady || songBusy))
    ) {
      return;
    }
    setEditStarting(true);
    setEditError(null);
    const options = buildOptions(selectedStyle.id);
    const result = await createStyleEdit(selectedStyle.id, selectedFootage.id, {
      songId: songReady && song ? song.id : undefined,
      options: Object.keys(options).length > 0 ? options : undefined,
      cutDeadSpace: selectedStyle.family === "tof" ? false : cutDeadSpace,
    });
    setEditStarting(false);
    if (!result.ok) {
      setEditError(result.error);
      return;
    }
    setActiveEdit(result.data.edit);
    setEdits((current) => [
      result.data.edit,
      ...current.filter((item) => item.id !== result.data.edit.id),
    ]);
  }

  function playOnHover(event: MouseEvent<HTMLVideoElement>) {
    const video = event.currentTarget;
    void video.play().catch(() => undefined);
  }

  function stopOnLeave(event: MouseEvent<HTMLVideoElement>) {
    const video = event.currentTarget;
    video.pause();
    video.currentTime = 0;
  }

  return (
    <section className="space-y-4" aria-labelledby="style-menu-title">
      <Card className="gap-0 border-white/[0.07] bg-card/60 p-4">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="flex items-start gap-3">
            <div className="grid size-9 shrink-0 place-items-center rounded-xl border border-violet-400/20 bg-violet-500/10 text-violet-300">
              <Wand2 className="size-4" />
            </div>
            <div className="min-w-0">
              <h2
                id="style-menu-title"
                className="text-sm font-medium text-zinc-100"
              >
                Style menu
              </h2>
              <p className="mt-1 max-w-3xl text-xs leading-relaxed text-muted-foreground">
                Pick the video you want to edit, then choose a style. The
                samples below are real reference edits from the style kits.
                Live previews on your video turn on as each style is built.
              </p>
            </div>
          </div>
          <Badge className="border border-violet-400/25 bg-violet-500/15 text-[11px] text-violet-200">
            {styles.length} {styles.length === 1 ? "style" : "styles"}
          </Badge>
        </div>

        <div className="mt-4 rounded-xl border border-white/[0.07] bg-white/[0.02] p-3">
          {footage.length === 0 ? (
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <p className="text-xs font-medium text-zinc-100">
                  No ready video in this project yet
                </p>
                <p className="mt-0.5 text-[11px] text-muted-foreground">
                  Add a video to the footage library, then come back to preview
                  a style on it.
                </p>
              </div>
              <Button
                asChild
                size="sm"
                variant="secondary"
                className="h-8 gap-1.5"
              >
                <Link href="/footage">
                  Go to Footage
                  <ArrowRight className="size-3.5" />
                </Link>
              </Button>
            </div>
          ) : (
            <div className="flex flex-wrap items-center gap-3">
              <label
                htmlFor="style-menu-footage"
                className="text-[11px] font-semibold uppercase tracking-[0.14em] text-zinc-500"
              >
                Video to edit
              </label>
              <select
                id="style-menu-footage"
                value={selectedFootage?.id ?? ""}
                onChange={(event) => changeFootage(event.target.value)}
                className="h-9 min-w-0 max-w-full flex-1 rounded-lg border border-white/[0.08] bg-[#141414] px-2.5 text-xs text-zinc-100 outline-none focus:border-violet-400/40 sm:max-w-md"
              >
                {footage.map((asset) => (
                  <option key={asset.id} value={asset.id}>
                    {footageName(asset)} · {formatClock(asset.duration_seconds)}
                  </option>
                ))}
              </select>
              {selectedFootage && (
                <div className="flex min-w-0 items-center gap-2.5">
                  <span className="block h-11 w-8 shrink-0 overflow-hidden rounded bg-black/40">
                    {selectedFootage.thumbnail_storage_key ? (
                      // eslint-disable-next-line @next/next/no-img-element -- authenticated thumbnail route
                      <img
                        src={`/api/footage/${selectedFootage.id}/thumbnail`}
                        alt=""
                        className="h-full w-full object-cover"
                        loading="lazy"
                      />
                    ) : (
                      <span className="flex h-full w-full items-center justify-center">
                        <Film className="size-3.5 text-zinc-700" />
                      </span>
                    )}
                  </span>
                  <span className="min-w-0 text-xs text-zinc-300">
                    <span className="block max-w-[220px] truncate">
                      {footageName(selectedFootage)}
                    </span>
                    <span className="mt-0.5 block text-[11px] text-zinc-500">
                      {formatClock(selectedFootage.duration_seconds)} ·{" "}
                      {selectedFootage.orientation}
                    </span>
                  </span>
                </div>
              )}
            </div>
          )}
        </div>
      </Card>

      {stylesError && (
        <div className="flex items-start gap-3 rounded-xl border border-red-400/20 bg-red-500/[0.07] px-4 py-3 text-sm">
          <Clapperboard className="mt-0.5 size-4 shrink-0 text-red-300" />
          <div className="space-y-1">
            <p className="font-medium text-red-100">Could not load the style menu</p>
            <p className="text-xs leading-relaxed text-red-200/80">
              {stylesError}
            </p>
          </div>
        </div>
      )}

      {!stylesError && styles.length > 0 && (
        <div className="space-y-5">
          {FAMILY_GROUPS.map((group) => {
            const groupStyles = styles.filter(
              (style) => style.family === group.family,
            );
            if (groupStyles.length === 0) return null;
            const GroupIcon = group.family === "tof" ? Music2 : Sparkles;
            return (
              <div key={group.family} className="space-y-2.5">
                <div className="flex flex-wrap items-end justify-between gap-2 px-1">
                  <div className="flex items-start gap-2">
                    <GroupIcon className="mt-0.5 size-3.5 shrink-0 text-zinc-500" />
                    <div>
                      <h3 className="text-sm font-medium text-zinc-100">
                        {group.title}
                      </h3>
                      <p className="mt-0.5 text-xs text-muted-foreground">
                        {group.note}
                      </p>
                    </div>
                  </div>
                  <span className="text-[11px] text-muted-foreground">
                    {groupStyles.length}{" "}
                    {groupStyles.length === 1 ? "style" : "styles"}
                  </span>
                </div>

                <div className="grid gap-3 sm:grid-cols-2 md:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5">
                  {groupStyles.map((style) => {
                    const selected = selectedStyleId === style.id;
                    return (
                      <article
                        key={style.id}
                        className={cn(
                          "group relative overflow-hidden rounded-xl border bg-card/60 transition-colors",
                          selected
                            ? "border-violet-400/50 ring-1 ring-violet-400/30"
                            : "border-white/[0.07] hover:border-white/[0.16]",
                        )}
                      >
                        <button
                          type="button"
                          aria-pressed={selected}
                          aria-label={`Select ${style.name}`}
                          onClick={() => selectStyle(style.id)}
                          className="block w-full cursor-pointer text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-violet-400/60"
                        >
                          <div className="relative aspect-[4/5] w-full overflow-hidden bg-[#0b0b0c]">
                            {style.preview.has_reference_video ? (
                              <video
                                src={`/api/styles/${style.id}/preview`}
                                poster={
                                  style.preview.has_poster
                                    ? `/api/styles/${style.id}/poster`
                                    : undefined
                                }
                                muted
                                loop
                                playsInline
                                preload="metadata"
                                onMouseEnter={playOnHover}
                                onMouseLeave={stopOnLeave}
                                className="h-full w-full object-contain"
                              />
                            ) : style.built ? (
                              <div className="flex h-full w-full flex-col items-center justify-center gap-2 bg-[radial-gradient(circle_at_30%_20%,rgba(139,92,246,0.16),transparent_55%)] px-4 text-center">
                                <span className="grid size-10 place-items-center rounded-full border border-violet-400/30 bg-violet-500/15 text-violet-200">
                                  <Play className="size-4 fill-current" />
                                </span>
                                <p className="text-[10px] font-semibold uppercase tracking-[0.12em] text-violet-200">
                                  Live preview on your video
                                </p>
                                <p className="text-[11px] leading-relaxed text-zinc-400">
                                  {style.family === "tof"
                                    ? "Select this style, add a song, then render 4 s."
                                    : "Select this style, then render 4 s on your clip."}
                                </p>
                              </div>
                            ) : (
                              <div className="flex h-full w-full flex-col items-center justify-center gap-2 px-4 text-center">
                                <Clapperboard className="size-6 text-zinc-600" />
                                <p className="text-[10px] font-semibold uppercase tracking-[0.12em] text-zinc-500">
                                  No reference clip yet
                                </p>
                                <p className="text-[11px] leading-relaxed text-zinc-500">
                                  Live preview comes when this style is built.
                                </p>
                              </div>
                            )}
                            {selected && (
                              <span className="absolute left-2 top-2 grid size-6 place-items-center rounded-full bg-violet-500 text-white shadow">
                                <Check className="size-3.5" />
                              </span>
                            )}
                            <span className="absolute bottom-2 left-2 rounded-full bg-black/65 px-2 py-0.5 text-[10px] font-medium text-zinc-200 backdrop-blur">
                              {familyLabel(style.family)}
                            </span>
                          </div>
                          <div className="space-y-1.5 p-3">
                            <h4 className="text-sm font-medium text-zinc-100">
                              {style.name}
                            </h4>
                            <p className="line-clamp-2 min-h-[2.4em] text-[11px] leading-relaxed text-muted-foreground">
                              {style.tagline}
                            </p>
                            <p className="text-[10px] text-zinc-500">
                              {style.preview.has_reference_video
                                ? `Reference clip · ${formatClock(style.preview.duration_seconds)}`
                                : style.built
                                  ? style.family === "tof"
                                    ? "Live preview · 4 s + song"
                                    : "Live preview · 4 s"
                                  : "Style guide only"}
                            </p>
                          </div>
                        </button>
                        {style.preview.has_reference_video && (
                          <button
                            type="button"
                            aria-label={`Play ${style.name} sample`}
                            title="Play sample"
                            onClick={() => setDetailStyle(style)}
                            className="absolute right-2 top-2 grid size-8 cursor-pointer place-items-center rounded-full border border-white/10 bg-black/65 text-zinc-100 backdrop-blur transition-colors hover:bg-black/85 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-violet-400/60"
                          >
                            <Play className="size-3.5 fill-current" />
                          </button>
                        )}
                      </article>
                    );
                  })}
                </div>
              </div>
            );
          })}
        </div>
      )}

      {selectedStyle && (
        <div className="space-y-3">
          <div className="flex flex-col gap-3 rounded-xl border border-violet-400/25 bg-violet-500/[0.06] p-4 sm:flex-row sm:items-center sm:justify-between">
            <div className="min-w-0">
              <p className="text-sm font-medium text-zinc-100">
                {selectedStyle.name}
                {selectedFootage ? ` for ${footageName(selectedFootage)}` : ""}
              </p>
              <p className="mt-1 max-w-3xl text-xs leading-relaxed text-zinc-300">
                {selectedStyle.description}
              </p>
              <p className="mt-1 text-[11px] text-zinc-500">
                {!selectedStyle.built
                  ? "Live preview on this video is not built yet."
                  : !selectedFootage
                    ? "Add a ready video to preview this style."
                    : isMusicStyle && songBusy
                      ? "Uploading the song and detecting its beat…"
                      : isMusicStyle && !songReady
                        ? "Add a song you own to preview this style."
                        : previewBusy
                          ? "Rendering your live preview. This takes about 15 seconds."
                          : previewReady
                            ? "Live preview ready. Play it below, or render it again."
                            : previewFailed
                              ? "The preview did not render. Try again below."
                              : isMusicStyle
                                ? "Live preview renders the first 4 s, cut on your song's beat."
                                : "Live preview renders the first 4 s of this video."}
              </p>
            </div>
            {selectedStyle.built ? (
              <Button
                size="sm"
                className="h-8 shrink-0 gap-1.5"
                disabled={
                  !selectedFootage ||
                  previewStarting ||
                  (isMusicStyle && (!songReady || songBusy))
                }
                title={
                  isMusicStyle && !songReady
                    ? "Add a song you own first."
                    : undefined
                }
                onClick={() => void startPreview()}
              >
                {previewStarting ? (
                  <Loader2 className="size-3.5 animate-spin" />
                ) : (
                  <Play className="size-3.5" />
                )}
                {previewStarting
                  ? "Starting…"
                  : previewReady
                    ? "Regenerate preview"
                    : "Preview on my video"}
              </Button>
            ) : (
              <Button
                disabled
                size="sm"
                className="h-8 shrink-0 gap-1.5"
                title="The editor for this style is not built yet."
              >
                <Play className="size-3.5" />
                Preview on my video
              </Button>
            )}
          </div>

          {(isMusicStyle || selectedStyle.built) && (
            <div className="rounded-xl border border-white/[0.07] bg-card/60 p-4">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div className="min-w-0">
                  <p className="flex items-center gap-1.5 text-xs font-medium text-zinc-100">
                    <Music2 className="size-3.5 text-violet-300" />
                    {isMusicStyle ? "Song for the beat edit" : "Music bed (optional)"}
                  </p>
                  <p className="mt-1 max-w-xl text-[11px] leading-relaxed text-muted-foreground">
                    {isMusicStyle
                      ? "Use a song you own. The app detects its beat and cuts your video on the beat."
                      : "Add a song you own to set a quiet music bed under your voice. The beat drops land on cut points."}
                  </p>
                </div>
                <div className="flex shrink-0 items-center gap-2">
                  <input
                    ref={songInputRef}
                    type="file"
                    accept={SONG_EXTENSIONS.join(",")}
                    className="hidden"
                    onChange={(event) => {
                      const file = event.target.files?.[0];
                      if (file) void uploadSong(file);
                    }}
                  />
                  <Button
                    size="sm"
                    variant="secondary"
                    className="h-8 gap-1.5"
                    disabled={songBusy}
                    onClick={() => songInputRef.current?.click()}
                  >
                    {songBusy ? (
                      <Loader2 className="size-3.5 animate-spin" />
                    ) : (
                      <Music2 className="size-3.5" />
                    )}
                    {songBusy
                      ? "Reading the song…"
                      : songReady
                        ? "Change song"
                        : isMusicStyle
                          ? "Choose song"
                          : "Add song"}
                  </Button>
                </div>
              </div>

              {songError && (
                <p className="mt-2 break-words text-xs leading-relaxed text-red-200/90">
                  {songError}
                </p>
              )}

              {songReady && song ? (
                <div className="mt-3 flex flex-wrap items-center gap-2 text-[11px] text-zinc-300">
                  <Badge className="max-w-full truncate border border-emerald-400/25 bg-emerald-500/15 text-[10px] text-emerald-200">
                    {song.filename}
                  </Badge>
                  <span>
                    {song.bpm !== null
                      ? `${Math.round(song.bpm)} BPM`
                      : "Beat ready"}
                  </span>
                  <span>·</span>
                  <span>{song.beats.length} beats</span>
                  <span>·</span>
                  <span>{formatClock(song.duration_seconds)}</span>
                </div>
              ) : (
                <p className="mt-2 text-[11px] text-zinc-500">
                  {songBusy
                    ? "Uploading and detecting the beat…"
                    : isMusicStyle
                      ? "No song added yet. MP3, WAV, M4A, AAC, OGG or FLAC, up to 60 MB."
                      : "No song added. Add MP3, WAV, M4A, AAC, OGG or FLAC up to 60 MB for a music bed."}
                </p>
              )}

              {selectedStyle.id === "gym-edits" ? (
                <div className="mt-3 flex flex-wrap items-center gap-2">
                  <label
                    htmlFor="style-music-word"
                    className="text-[11px] font-semibold uppercase tracking-[0.12em] text-zinc-500"
                  >
                    Big word
                  </label>
                  <input
                    id="style-music-word"
                    value={musicWord}
                    onChange={(event) =>
                      setMusicWord(event.target.value.slice(0, 24))
                    }
                    maxLength={24}
                    placeholder="DISCIPLINE"
                    className="h-8 w-44 rounded-lg border border-white/[0.08] bg-[#141414] px-2.5 text-xs uppercase text-zinc-100 outline-none focus:border-violet-400/40"
                  />
                </div>
              ) : selectedStyle.id === "vlog-edits" ? (
                <div className="mt-3 flex flex-wrap items-center gap-2">
                  <label
                    htmlFor="style-music-title"
                    className="text-[11px] font-semibold uppercase tracking-[0.12em] text-zinc-500"
                  >
                    Title
                  </label>
                  <input
                    id="style-music-title"
                    value={musicTitle}
                    onChange={(event) =>
                      setMusicTitle(event.target.value.slice(0, 60))
                    }
                    maxLength={60}
                    placeholder="ONE DAY|TWO WHEELS"
                    className="h-8 min-w-[200px] flex-1 rounded-lg border border-white/[0.08] bg-[#141414] px-2.5 text-xs uppercase text-zinc-100 outline-none focus:border-violet-400/40"
                  />
                  <label
                    htmlFor="style-music-place"
                    className="text-[11px] font-semibold uppercase tracking-[0.12em] text-zinc-500"
                  >
                    Place
                  </label>
                  <input
                    id="style-music-place"
                    value={musicPlace}
                    onChange={(event) =>
                      setMusicPlace(event.target.value.slice(0, 32))
                    }
                    maxLength={32}
                    placeholder="LISBON"
                    className="h-8 w-36 rounded-lg border border-white/[0.08] bg-[#141414] px-2.5 text-xs uppercase text-zinc-100 outline-none focus:border-violet-400/40"
                  />
                </div>
              ) : null}
            </div>
          )}

          {selectedStyle.built &&
            selectedFootage &&
            (livePreview || previewError || previewStarting) && (
              <Card
                className="gap-0 border-white/[0.07] bg-card/60 p-4"
                aria-label="Live style preview"
              >
                <div className="flex flex-col gap-4 sm:flex-row sm:items-start">
                  <div
                    className={cn(
                      "mx-auto w-full shrink-0 sm:mx-0",
                      previewIsWide
                        ? "max-w-[420px]"
                        : livePreview?.width === livePreview?.height
                          ? "max-w-[260px]"
                          : "max-w-[220px]",
                    )}
                  >
                    <div className="overflow-hidden rounded-xl border border-white/[0.08] bg-black">
                      {previewReady && livePreview ? (
                        <video
                          key={livePreview.updated_at}
                          src={`/api/style-previews/${livePreview.id}/video?t=${encodeURIComponent(livePreview.updated_at)}`}
                          controls
                          autoPlay
                          loop
                          muted
                          playsInline
                          style={{ aspectRatio: previewAspect }}
                          className="max-h-[420px] w-full object-contain"
                        />
                      ) : previewFailed ? (
                        <div
                          style={{ aspectRatio: previewAspect }}
                          className="flex flex-col items-center justify-center gap-2 p-4 text-center text-xs text-red-200"
                        >
                          <CircleAlert className="size-5" />
                          Preview failed
                        </div>
                      ) : (
                        <div
                          style={{ aspectRatio: previewAspect }}
                          className="flex flex-col items-center justify-center gap-2 p-4 text-center"
                        >
                          <Loader2 className="size-5 animate-spin text-violet-300" />
                          <span className="text-xs text-zinc-200">
                            Rendering {selectedStyle.name} preview…{" "}
                            {livePreview?.progress ?? 0}%
                          </span>
                          <span className="text-[11px] leading-relaxed text-muted-foreground">
                            The worker renders the style from your clip. It
                            takes about 15 to 40 seconds.
                          </span>
                        </div>
                      )}
                    </div>
                  </div>

                  <div className="min-w-0 flex-1 space-y-2">
                    <div className="flex flex-wrap items-center gap-2">
                      <Badge className="border border-violet-400/25 bg-violet-500/15 text-[10px] text-violet-200">
                        Live preview
                      </Badge>
                      <span className="text-xs text-muted-foreground">
                        {selectedStyle.name} on {footageName(selectedFootage)}
                      </span>
                    </div>
                    {previewReady && livePreview ? (
                      <>
                        <p className="text-sm text-zinc-200">
                          Your first{" "}
                          {livePreview.duration_seconds !== null
                            ? `${livePreview.duration_seconds.toFixed(1)} s`
                            : "4 s"}{" "}
                          in {selectedStyle.name}.
                        </p>
                        <p className="text-xs leading-relaxed text-muted-foreground">
                          {livePreview.width ?? 540} ×{" "}
                          {livePreview.height ?? 960} · {selectedStyle.tagline}
                        </p>
                        <p className="text-[11px] leading-relaxed text-muted-foreground">
                          {selectedStyle.family === "tof"
                            ? `Rendered from your clip and your song with the ${selectedStyle.name} kit.`
                            : `Rendered from your clip with the ${selectedStyle.name} kit.`}{" "}
                          The preview loops muted here. Use the player controls
                          to unmute.
                        </p>
                      </>
                    ) : previewFailed ? (
                      <>
                        <p className="text-sm font-medium text-red-200">
                          Preview did not render
                        </p>
                        <p className="break-words text-xs leading-relaxed text-red-200/80">
                          {previewError ??
                            livePreview?.error ??
                            "Try again."}
                        </p>
                        <Button
                          size="sm"
                          variant="outline"
                          className="h-8 gap-1.5"
                          disabled={previewStarting}
                          onClick={() => void startPreview()}
                        >
                          <Play className="size-3.5" />
                          Try again
                        </Button>
                      </>
                    ) : (
                      <>
                        <p className="text-sm text-zinc-200">
                          {previewStarting
                            ? "Starting the render job…"
                            : "The style menu will show the video here when the render finishes."}
                        </p>
                        <p className="text-xs leading-relaxed text-muted-foreground">
                          {selectedStyle.family === "tof"
                            ? "The preview uses your clip and your song, cut on the beat."
                            : "The preview uses your clip, your voice track and your transcript words."}
                        </p>
                      </>
                    )}
                  </div>
                </div>
              </Card>
            )}
        </div>
      )}

      {selectedStyle && selectedStyle.built && selectedFootage && (
        <div className="space-y-3">
          <div className="flex flex-col gap-3 rounded-xl border border-white/[0.07] bg-card/60 p-4 sm:flex-row sm:items-center sm:justify-between">
            <div className="min-w-0 space-y-2">
              <p className="flex items-center gap-1.5 text-xs font-medium text-zinc-100">
                <Scissors className="size-3.5 text-violet-300" />
                Full-length edit
              </p>
              <p className="max-w-2xl text-[11px] leading-relaxed text-muted-foreground">
                Renders the whole clip in {selectedStyle.name}: cuts dead space
                from word timestamps, remaps captions and cards to the spoken
                words, and adds the music under the voice. Up to 90 seconds.
              </p>
              {!isMusicStyle ? (
                <label className="flex cursor-pointer items-center gap-2 text-xs text-zinc-300">
                  <input
                    type="checkbox"
                    checked={cutDeadSpace}
                    onChange={(event) => setCutDeadSpace(event.target.checked)}
                    className="size-3.5 accent-violet-500"
                  />
                  Cut dead space (stutters, filler, long pauses)
                </label>
              ) : (
                <p className="text-[11px] text-muted-foreground">
                  {songReady && song
                    ? `Song: ${song.filename} · full clip cut on the beat`
                    : "Add a song above to render this style."}
                </p>
              )}
              {!isMusicStyle && (
                <p className="text-[11px] text-muted-foreground">
                  {songReady && song
                    ? `Music bed: ${song.filename} (ducked under your voice)`
                    : "Music bed: none. Add a song above to put music under your voice."}
                </p>
              )}
            </div>
            <Button
              size="sm"
              className="h-8 shrink-0 gap-1.5"
              disabled={editBusy || (isMusicStyle && (!songReady || songBusy))}
              title={
                isMusicStyle && !songReady
                  ? "Add a song you own first."
                  : undefined
              }
              onClick={() => void startFullEdit()}
            >
              {editBusy ? (
                <Loader2 className="size-3.5 animate-spin" />
              ) : (
                <Wand2 className="size-3.5" />
              )}
              {editBusy
                ? "Rendering…"
                : editReady
                  ? "Render again"
                  : "Render full edit"}
            </Button>
          </div>

          {(activeEdit || editError || editStarting) && (
            <Card
              className="gap-0 border-white/[0.07] bg-card/60 p-4"
              aria-label="Full edit result"
            >
              <div className="flex flex-col gap-4 sm:flex-row sm:items-start">
                <div
                  className={cn(
                    "mx-auto w-full shrink-0 sm:mx-0",
                    editIsWide
                      ? "max-w-[420px]"
                      : activeEdit?.width === activeEdit?.height
                        ? "max-w-[260px]"
                        : "max-w-[220px]",
                  )}
                >
                  <div className="overflow-hidden rounded-xl border border-white/[0.08] bg-black">
                    {editReady && activeEdit ? (
                      <video
                        key={activeEdit.updated_at}
                        src={`/api/style-edits/${activeEdit.id}/video?t=${encodeURIComponent(activeEdit.updated_at)}`}
                        controls
                        playsInline
                        style={{ aspectRatio: editAspect }}
                        className="max-h-[460px] w-full object-contain"
                      />
                    ) : editFailed ? (
                      <div
                        style={{ aspectRatio: editAspect }}
                        className="flex flex-col items-center justify-center gap-2 p-4 text-center text-xs text-red-200"
                      >
                        <CircleAlert className="size-5" />
                        Full edit failed
                      </div>
                    ) : (
                      <div
                        style={{ aspectRatio: editAspect }}
                        className="flex flex-col items-center justify-center gap-3 p-4 text-center"
                      >
                        <Loader2 className="size-5 animate-spin text-violet-300" />
                        <span className="text-xs text-zinc-200">
                          Rendering full edit… {activeEdit?.progress ?? 0}%
                        </span>
                        <span className="h-1.5 w-full max-w-[160px] overflow-hidden rounded-full bg-white/10">
                          <span
                            className="block h-full rounded-full bg-violet-400 transition-[width]"
                            style={{ width: `${activeEdit?.progress ?? 5}%` }}
                          />
                        </span>
                        <span className="text-[11px] leading-relaxed text-muted-foreground">
                          Longer clips take more time. This page updates as the
                          worker renders.
                        </span>
                      </div>
                    )}
                  </div>
                </div>

                <div className="min-w-0 flex-1 space-y-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <Badge className="border border-violet-400/25 bg-violet-500/15 text-[10px] text-violet-200">
                      Full edit
                    </Badge>
                    <span className="text-xs text-muted-foreground">
                      {activeEdit
                        ? `${styles.find((style) => style.id === activeEdit.style_id)?.name ?? activeEdit.style_id} · ${footageName(selectedFootage)}`
                        : `${selectedStyle.name} · ${footageName(selectedFootage)}`}
                    </span>
                  </div>
                  {editReady && activeEdit ? (
                    <>
                      <p className="text-sm text-zinc-200">
                        {activeEdit.title} · {formatClock(activeEdit.duration_seconds)}
                      </p>
                      <p className="text-xs leading-relaxed text-muted-foreground">
                        {activeEdit.width ?? 1080} × {activeEdit.height ?? 1920}
                        {activeEditMeta?.cleanup?.applied
                          ? ` · cut ${activeEditMeta.cleanup.cuts?.length ?? 0} dead-space ${(activeEditMeta.cleanup.cuts?.length ?? 0) === 1 ? "section" : "sections"} (${(activeEditMeta.cleanup.removed_seconds ?? 0).toFixed(1)} s removed)`
                          : activeEdit.cut_dead_space &&
                              activeEdit.style_id !== "gym-edits" &&
                              activeEdit.style_id !== "vlog-edits"
                            ? " · no dead space found to cut"
                            : ""}
                        {activeEditMeta?.music?.ducked
                          ? " · music bed under voice"
                          : ""}
                      </p>
                      <p className="text-[11px] leading-relaxed text-muted-foreground">
                        Play the edit with sound, or download the MP4.
                      </p>
                      <div className="flex flex-wrap gap-2 pt-1">
                        <Button
                          asChild
                          size="sm"
                          variant="secondary"
                          className="h-8 gap-1.5"
                        >
                          <a
                            href={`/api/style-edits/${activeEdit.id}/video`}
                            download={`${activeEdit.style_id}-edit.mp4`}
                          >
                            <Download className="size-3.5" />
                            Download MP4
                          </a>
                        </Button>
                      </div>
                    </>
                  ) : editFailed ? (
                    <>
                      <p className="text-sm font-medium text-red-200">
                        Full edit did not render
                      </p>
                      <p className="text-xs leading-relaxed text-red-200/80">
                        {editError ??
                          activeEdit?.error ??
                          "Something went wrong. Try again."}
                      </p>
                    </>
                  ) : (
                    <>
                      <p className="text-sm text-zinc-200">
                        {editStarting
                          ? "Starting the full edit job…"
                          : `Rendering ${selectedStyle.name} on the whole clip…`}
                      </p>
                      <p className="text-xs leading-relaxed text-muted-foreground">
                        {selectedStyle.family === "tof"
                          ? "The worker cuts the clip on your song's beat for the full length."
                          : "The worker cuts dead space, remaps the words, then renders every caption and card in this style."}
                      </p>
                    </>
                  )}
                </div>
              </div>
            </Card>
          )}
        </div>
      )}

      {edits.length > 0 && (
        <Card className="gap-0 border-white/[0.07] bg-card/60 p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <p className="text-xs font-medium text-zinc-100">
                Recent full edits
              </p>
              <p className="mt-0.5 text-[11px] text-muted-foreground">
                Saved full-length renders in this project.
              </p>
            </div>
            <span className="text-[11px] text-muted-foreground">
              {edits.length}
            </span>
          </div>
          <ul className="mt-3 divide-y divide-white/[0.06]">
            {edits.slice(0, 6).map((editItem) => (
              <li
                key={editItem.id}
                className="flex flex-wrap items-center justify-between gap-2 py-2 first:pt-0 last:pb-0"
              >
                <div className="min-w-0">
                  <p className="truncate text-xs text-zinc-200">
                    {editItem.title}
                    <span className="text-muted-foreground">
                      {" "}
                      ·{" "}
                      {styles.find((style) => style.id === editItem.style_id)
                        ?.name ?? editItem.style_id}
                    </span>
                  </p>
                  <p className="mt-0.5 text-[11px] text-muted-foreground">
                    {editItem.status === "ready"
                      ? `${formatClock(editItem.duration_seconds)} · ${editItem.width ?? ""}×${editItem.height ?? ""}`
                      : editItem.status === "failed"
                        ? `Failed · ${editItem.error ?? "Try again."}`
                        : `${editItem.status === "queued" ? "Queued" : "Rendering"} · ${editItem.progress}%`}
                  </p>
                </div>
                {editItem.status === "ready" ? (
                  <div className="flex items-center gap-1.5">
                    <Button
                      size="sm"
                      variant="ghost"
                      className="h-7 px-2 text-[11px]"
                      onClick={() => {
                        setActiveEdit(editItem);
                        setEditError(null);
                      }}
                    >
                      View
                    </Button>
                    <Button
                      asChild
                      size="sm"
                      variant="secondary"
                      className="h-7 gap-1 px-2 text-[11px]"
                    >
                      <a
                        href={`/api/style-edits/${editItem.id}/video`}
                        download={`${editItem.style_id}-edit.mp4`}
                      >
                        <Download className="size-3" />
                        MP4
                      </a>
                    </Button>
                  </div>
                ) : (
                  <Badge
                    className={cn(
                      "text-[10px]",
                      editItem.status === "failed"
                        ? "border border-red-400/25 bg-red-500/15 text-red-200"
                        : "border border-violet-400/25 bg-violet-500/15 text-violet-200",
                    )}
                  >
                    {editItem.status}
                  </Badge>
                )}
              </li>
            ))}
          </ul>
        </Card>
      )}

      <Dialog
        open={detailStyle !== null}
        onOpenChange={(open) => {
          if (!open) setDetailStyle(null);
        }}
      >
        <DialogContent className="max-h-[92vh] gap-0 overflow-y-auto p-0 sm:max-w-3xl">
          {detailStyle && (
            <>
              <DialogHeader className="border-b border-white/[0.06] px-5 py-4">
                <DialogTitle className="flex flex-wrap items-center gap-2">
                  {detailStyle.name}
                  <Badge className="border border-white/10 bg-white/[0.04] text-[10px] text-zinc-300">
                    {familyLabel(detailStyle.family)}
                  </Badge>
                </DialogTitle>
                <DialogDescription>{detailStyle.tagline}</DialogDescription>
              </DialogHeader>
              <div className="grid gap-5 p-5 md:grid-cols-[minmax(0,280px)_minmax(0,1fr)]">
                <div className="overflow-hidden rounded-xl border border-white/[0.07] bg-black">
                  <video
                    key={detailStyle.id}
                    src={`/api/styles/${detailStyle.id}/preview`}
                    poster={
                      detailStyle.preview.has_poster
                        ? `/api/styles/${detailStyle.id}/poster`
                        : undefined
                    }
                    controls
                    autoPlay
                    muted
                    loop
                    playsInline
                    className="max-h-[60vh] w-full object-contain"
                  />
                </div>
                <div className="space-y-4">
                  <p className="text-sm leading-relaxed text-zinc-300">
                    {detailStyle.description}
                  </p>
                  <div>
                    <h4 className="text-[11px] font-semibold uppercase tracking-[0.14em] text-zinc-500">
                      What it does
                    </h4>
                    <ul className="mt-1.5 space-y-1.5">
                      {detailStyle.features.map((feature) => (
                        <li
                          key={feature}
                          className="flex items-start gap-2 text-xs leading-relaxed text-zinc-300"
                        >
                          <Check className="mt-0.5 size-3.5 shrink-0 text-violet-300" />
                          {feature}
                        </li>
                      ))}
                    </ul>
                  </div>
                  <div>
                    <h4 className="text-[11px] font-semibold uppercase tracking-[0.14em] text-zinc-500">
                      Needs
                    </h4>
                    <ul className="mt-1.5 space-y-1.5">
                      {detailStyle.inputs.map((input) => (
                        <li
                          key={input}
                          className="flex items-start gap-2 text-xs leading-relaxed text-zinc-300"
                        >
                          <span className="mt-1.5 size-1 shrink-0 rounded-full bg-zinc-500" />
                          {input}
                        </li>
                      ))}
                    </ul>
                  </div>
                  <p className="text-xs leading-relaxed text-muted-foreground">
                    {detailStyle.built
                      ? "Live preview on your video is ready in the style menu. This clip is the real style reference from the kit."
                      : "Live preview on your video is not built yet. This clip is the real style reference from the kit."}
                  </p>
                </div>
              </div>
            </>
          )}
        </DialogContent>
      </Dialog>
    </section>
  );
}
