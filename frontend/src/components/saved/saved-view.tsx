"use client";

import { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import type { LucideIcon } from "lucide-react";
import { toast } from "sonner";
import {
  Bookmark,
  BookmarkX,
  CircleAlert,
  Clapperboard,
  ExternalLink,
  FileStack,
  Layers,
  Lightbulb,
  Link2,
  Loader2,
  Plus,
  Radar,
  Trash2,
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
import { createContent } from "@/lib/actions/content";
import { createVideoReference } from "@/lib/actions/research";
import { removeSaved } from "@/lib/actions/saved";
import type { SavedItem, SavedItemType } from "@/lib/api/types";
import { cn } from "@/lib/utils";

interface SavedViewProps {
  projectId: string;
  projectName: string;
  initialItems: SavedItem[];
  initialTotal: number;
  initialError: string | null;
}

type FilterValue = "all" | SavedItemType;

const TYPE_META: Record<
  SavedItemType,
  { label: string; short: string; chip: string; icon: LucideIcon }
> = {
  outlier_video: {
    label: "Outlier video",
    short: "Outlier videos",
    chip: "border-amber-400/25 bg-amber-500/15 text-amber-200",
    icon: Radar,
  },
  edit_blueprint: {
    label: "Blueprint",
    short: "Blueprints",
    chip: "border-violet-400/25 bg-violet-500/15 text-violet-200",
    icon: Layers,
  },
  editing_template: {
    label: "Template",
    short: "Templates",
    chip: "border-teal-400/25 bg-teal-500/15 text-teal-200",
    icon: FileStack,
  },
  reference_video: {
    label: "Reference video",
    short: "References",
    chip: "border-sky-400/25 bg-sky-500/15 text-sky-200",
    icon: Clapperboard,
  },
  content_idea: {
    label: "Content idea",
    short: "Ideas",
    chip: "border-emerald-400/25 bg-emerald-500/15 text-emerald-200",
    icon: Lightbulb,
  },
};

const FILTER_ORDER: FilterValue[] = [
  "all",
  "outlier_video",
  "edit_blueprint",
  "editing_template",
  "reference_video",
  "content_idea",
];

function formatCount(value: unknown): string {
  if (typeof value !== "number" || !Number.isFinite(value)) return "—";
  const abs = Math.abs(value);
  if (abs >= 1_000_000) return `${(value / 1_000_000).toFixed(1).replace(/\.0$/, "")}M`;
  if (abs >= 1_000) return `${(value / 1_000).toFixed(1).replace(/\.0$/, "")}K`;
  return String(Math.round(value));
}

function formatDate(value: string | null | undefined): string {
  if (!value) return "—";
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return "—";
  return parsed.toISOString().slice(0, 10);
}

function textValue(data: Record<string, unknown>, key: string): string | null {
  const value = data[key];
  return typeof value === "string" && value ? value : null;
}

function numberValue(data: Record<string, unknown>, key: string): number | null {
  const value = data[key];
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

export function SavedView({
  projectId,
  projectName,
  initialItems,
  initialTotal,
  initialError,
}: SavedViewProps) {
  const router = useRouter();
  const [items, setItems] = useState<SavedItem[]>(initialItems);
  const [total, setTotal] = useState(initialTotal);
  const [filter, setFilter] = useState<FilterValue>("all");
  const [removeTarget, setRemoveTarget] = useState<SavedItem | null>(null);
  const [removing, setRemoving] = useState(false);
  const [draftBusyId, setDraftBusyId] = useState<string | null>(null);
  const [referenceBusyId, setReferenceBusyId] = useState<string | null>(null);
  const [referenceIds, setReferenceIds] = useState<Record<string, string>>({});

  const counts = items.reduce<Record<string, number>>((accumulator, item) => {
    accumulator[item.item_type] = (accumulator[item.item_type] ?? 0) + 1;
    return accumulator;
  }, {});
  const filtered = filter === "all" ? items : items.filter((item) => item.item_type === filter);

  async function confirmRemove() {
    if (!removeTarget || removing) return;
    const target = removeTarget;
    setRemoving(true);
    const result = await removeSaved(target.id);
    setRemoving(false);
    if (!result.ok) {
      toast.error(result.error);
      return;
    }
    setRemoveTarget(null);
    setItems((previous) => previous.filter((item) => item.id !== target.id));
    setTotal((previous) => Math.max(0, previous - 1));
    toast.success("Removed from saved.");
    router.refresh();
  }

  async function handleCreateDraft(item: SavedItem) {
    if (!item.edit_blueprint_id) {
      toast.error("This item has no blueprint.");
      return;
    }
    setDraftBusyId(item.id);
    const result = await createContent({ projectId, blueprintId: item.edit_blueprint_id });
    setDraftBusyId(null);
    if (!result.ok) {
      toast.error(result.error);
      return;
    }
    toast.success("Content draft created.");
    router.push(`/content?id=${result.data.id}`);
  }

  async function handleUseAsReference(item: SavedItem) {
    if (!item.creator_video_id) {
      toast.error("This item has no research video.");
      return;
    }
    setReferenceBusyId(item.id);
    const result = await createVideoReference({ projectId, videoId: item.creator_video_id });
    setReferenceBusyId(null);
    if (!result.ok) {
      toast.error(result.error);
      return;
    }
    setReferenceIds((previous) => ({ ...previous, [item.id]: result.data.reference.id }));
    toast.success("Added to References as a YouTube link.");
  }

  return (
    <div className="space-y-5">
      <div className="flex items-start gap-3">
        <div className="grid size-10 shrink-0 place-items-center rounded-xl border border-violet-400/20 bg-violet-500/10 text-violet-300">
          <Bookmark className="size-5" />
        </div>
        <div className="min-w-0">
          <h1 className="text-2xl font-semibold tracking-tight text-zinc-50">Saved</h1>
          <p className="mt-1 max-w-2xl text-sm leading-relaxed text-muted-foreground">
            One collection for outlier videos, editing blueprints, reference
            videos and content ideas. Send saved blueprints into Content or keep
            research videos as reference links.
          </p>
          <p className="mt-1 text-xs text-muted-foreground/80">
            Project · {projectName} · {total} {total === 1 ? "item" : "items"}
          </p>
        </div>
      </div>

      {initialError && (
        <div className="flex items-start gap-3 rounded-xl border border-red-400/20 bg-red-500/[0.07] px-4 py-3 text-sm">
          <CircleAlert className="mt-0.5 size-4 shrink-0 text-red-300" />
          <div className="space-y-1">
            <p className="font-medium text-red-100">Could not load saved items</p>
            <p className="text-xs leading-relaxed text-red-200/80">{initialError}</p>
          </div>
        </div>
      )}

      <div className="flex flex-wrap items-center gap-1.5">
        {FILTER_ORDER.map((option) => {
          const label =
            option === "all" ? "All" : TYPE_META[option].short;
          const count = option === "all" ? items.length : counts[option] ?? 0;
          const active = filter === option;
          return (
            <button
              key={option}
              type="button"
              onClick={() => setFilter(option)}
              aria-pressed={active}
              className={cn(
                "inline-flex cursor-pointer items-center gap-1.5 rounded-lg border px-2.5 py-1 text-xs transition-colors",
                active
                  ? "border-violet-400/35 bg-violet-500/[0.12] text-zinc-100"
                  : "border-white/[0.07] bg-white/[0.02] text-muted-foreground hover:text-zinc-200",
              )}
            >
              {label}
              <span className="text-[10px] text-muted-foreground/80">{count}</span>
            </button>
          );
        })}
        <div className="ml-auto flex items-center gap-2">
          <Link
            href="/research"
            className="inline-flex h-7 items-center gap-1.5 rounded-lg border border-white/[0.08] bg-white/[0.03] px-2.5 text-xs text-zinc-200 transition-colors hover:bg-white/[0.07]"
          >
            <Radar className="size-3" />
            Research
          </Link>
          <Link
            href="/references"
            className="inline-flex h-7 items-center gap-1.5 rounded-lg border border-white/[0.08] bg-white/[0.03] px-2.5 text-xs text-zinc-200 transition-colors hover:bg-white/[0.07]"
          >
            <Clapperboard className="size-3" />
            References
          </Link>
        </div>
      </div>

      {items.length === 0 ? (
        <Card className="border-dashed border-white/[0.12] bg-card/40 px-5 py-12 text-center">
          <div className="mx-auto flex max-w-md flex-col items-center gap-2.5">
            <div className="grid size-11 place-items-center rounded-2xl border border-white/[0.08] bg-white/[0.03] text-violet-300">
              <Bookmark className="size-5" />
            </div>
            <h2 className="text-sm font-medium text-zinc-100">No saved items yet</h2>
            <p className="text-xs leading-relaxed text-muted-foreground">
              Save outlier videos from Research or save a blueprint from
              References. Saved items appear here for quick reuse.
            </p>
            <div className="mt-1 flex flex-wrap items-center justify-center gap-2">
              <Button asChild size="sm" variant="secondary" className="h-7 gap-1.5">
                <Link href="/research">Open Research</Link>
              </Button>
              <Button asChild size="sm" variant="secondary" className="h-7 gap-1.5">
                <Link href="/references">Open References</Link>
              </Button>
            </div>
          </div>
        </Card>
      ) : filtered.length === 0 ? (
        <Card className="border-dashed border-white/[0.12] bg-card/40 px-5 py-8 text-center text-xs text-muted-foreground">
          No saved items of this type.
        </Card>
      ) : (
        <div className="grid gap-3 lg:grid-cols-2">
          {filtered.map((item) => {
            const meta = TYPE_META[item.item_type];
            const Icon = meta.icon;
            const url = textValue(item.data, "url");
            const thumbnail = textValue(item.data, "thumbnail_url");
            const creatorHandle =
              textValue(item.data, "creator_handle") ?? textValue(item.data, "creator_name");
            const views = numberValue(item.data, "views");
            const outlierLabel = textValue(item.data, "outlier_label");
            const shots = numberValue(item.data, "shots");
            const version = numberValue(item.data, "version");
            const referenceId = referenceIds[item.id];
            const isBlueprint =
              item.item_type === "edit_blueprint" || item.item_type === "editing_template";
            return (
              <Card key={item.id} className="gap-0 border-white/[0.07] bg-card/60 p-4">
                <div className="flex items-start gap-3">
                  {item.item_type === "outlier_video" && thumbnail ? (
                    <a
                      href={url ?? "#"}
                      target="_blank"
                      rel="noreferrer"
                      className="block h-16 w-28 shrink-0 overflow-hidden rounded-lg border border-white/[0.06] bg-black/40"
                      aria-label={`Open ${item.title} on YouTube`}
                    >
                      {/* eslint-disable-next-line @next/next/no-img-element -- public YouTube thumbnail URL */}
                      <img
                        src={thumbnail}
                        alt=""
                        className="h-full w-full object-cover"
                        loading="lazy"
                        referrerPolicy="no-referrer"
                      />
                    </a>
                  ) : (
                    <span
                      className={cn(
                        "grid size-9 shrink-0 place-items-center rounded-xl border",
                        meta.chip,
                      )}
                    >
                      <Icon className="size-4" />
                    </span>
                  )}
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <Badge className={cn("border text-[10px]", meta.chip)}>
                        {meta.label}
                      </Badge>
                      <span className="text-[11px] text-muted-foreground">
                        Saved {formatDate(item.created_at)}
                      </span>
                    </div>
                    <h2 className="mt-1.5 text-sm font-medium leading-snug text-zinc-100">
                      {item.title}
                    </h2>
                    {item.notes && (
                      <p className="mt-1 text-xs leading-relaxed text-muted-foreground">
                        {item.notes}
                      </p>
                    )}
                    {item.item_type === "outlier_video" && (
                      <p className="mt-1 text-[11px] text-muted-foreground">
                        {creatorHandle ?? "Unknown creator"}
                        {views !== null ? ` · ${formatCount(views)} views` : ""}
                        {outlierLabel
                          ? ` · ${outlierLabel.replace("_", " ")}`
                          : ""}
                      </p>
                    )}
                    {isBlueprint && (
                      <p className="mt-1 text-[11px] text-muted-foreground">
                        {version !== null ? `Version ${version}` : "Blueprint"}
                        {shots !== null ? ` · ${shots} shots` : ""}
                        {" · Create a content draft from this blueprint."}
                      </p>
                    )}
                    {item.item_type === "reference_video" && (
                      <p className="mt-1 text-[11px] text-muted-foreground">
                        {textValue(item.data, "platform") ?? "Reference"}
                        {textValue(item.data, "analysis_status")
                          ? ` · ${textValue(item.data, "analysis_status")}`
                          : ""}
                      </p>
                    )}
                  </div>
                </div>

                <div className="mt-3 flex flex-wrap items-center gap-2">
                  {isBlueprint && item.edit_blueprint_id && (
                    <Button
                      size="sm"
                      className="h-7 gap-1.5 bg-zinc-50 text-zinc-950 hover:bg-zinc-200"
                      disabled={draftBusyId === item.id}
                      onClick={() => void handleCreateDraft(item)}
                    >
                      {draftBusyId === item.id ? (
                        <Loader2 className="size-3 animate-spin" />
                      ) : (
                        <Plus className="size-3" />
                      )}
                      Create draft
                    </Button>
                  )}
                  {item.item_type === "outlier_video" && (
                    <>
                      {url && (
                        <a
                          href={url}
                          target="_blank"
                          rel="noreferrer"
                          className="inline-flex h-7 items-center gap-1.5 rounded-lg border border-white/[0.08] bg-white/[0.03] px-2.5 text-xs text-zinc-200 transition-colors hover:bg-white/[0.07]"
                        >
                          <ExternalLink className="size-3" />
                          YouTube
                        </a>
                      )}
                      {referenceId ? (
                        <Link
                          href="/references"
                          className="inline-flex h-7 items-center gap-1.5 rounded-lg border border-emerald-400/25 bg-emerald-500/10 px-2.5 text-xs text-emerald-200"
                        >
                          In References
                        </Link>
                      ) : (
                        <Button
                          size="sm"
                          variant="secondary"
                          className="h-7 gap-1.5"
                          disabled={referenceBusyId === item.id}
                          onClick={() => void handleUseAsReference(item)}
                        >
                          {referenceBusyId === item.id ? (
                            <Loader2 className="size-3 animate-spin" />
                          ) : (
                            <Link2 className="size-3" />
                          )}
                          Use as reference
                        </Button>
                      )}
                    </>
                  )}
                  {item.item_type === "reference_video" && (
                    <Button asChild size="sm" variant="secondary" className="h-7 gap-1.5">
                      <Link href="/references">
                        <Clapperboard className="size-3" />
                        Open References
                      </Link>
                    </Button>
                  )}
                  {item.item_type === "content_idea" && item.content_item_id && (
                    <Button asChild size="sm" variant="secondary" className="h-7 gap-1.5">
                      <Link href={`/content?id=${item.content_item_id}`}>
                        <BookmarkX className="size-3" />
                        Open content
                      </Link>
                    </Button>
                  )}
                  <Button
                    size="icon-sm"
                    variant="ghost"
                    aria-label={`Remove ${item.title}`}
                    title="Remove from saved"
                    className="ml-auto text-zinc-500 hover:bg-red-500/10 hover:text-red-300"
                    onClick={() => setRemoveTarget(item)}
                  >
                    <Trash2 className="size-3.5" />
                  </Button>
                </div>
              </Card>
            );
          })}
        </div>
      )}

      <AlertDialog
        open={removeTarget !== null}
        onOpenChange={(open) => {
          if (!open && !removing) setRemoveTarget(null);
        }}
      >
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>
              Remove “{removeTarget ? removeTarget.title : "item"}”?
            </AlertDialogTitle>
            <AlertDialogDescription>
              This only removes the item from your saved collection. The source
              video, reference, blueprint or content stays in its project.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel disabled={removing}>Cancel</AlertDialogCancel>
            <Button
              variant="destructive"
              className="h-8 gap-1.5"
              disabled={removing}
              onClick={() => void confirmRemove()}
            >
              {removing && <Loader2 className="size-3.5 animate-spin" />}
              Remove item
            </Button>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}
