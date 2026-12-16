"use client";

import { useState } from "react";
import Link from "next/link";
import { toast } from "sonner";
import {
  ArrowRight,
  CircleAlert,
  Film,
  Image as ImageIcon,
  Loader2,
  Palette,
  Plus,
  Save,
  Star,
  Trash2,
  Upload,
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
  completeBrandAssetUpload,
  createBrandAssetUpload,
  createBrandKit,
  deleteBrandAsset,
  deleteBrandKit,
  listBrandKits,
  updateBrandKit,
} from "@/lib/actions/brand";
import type {
  BrandAnchor,
  BrandAsset,
  BrandCaptionStyle,
  BrandColors,
  BrandDefaultFormat,
  BrandEditingStyle,
  BrandFontFamily,
  BrandFonts,
  BrandIntroOutro,
  BrandKit,
  BrandOverlaySlot,
  BrandTextPosition,
} from "@/lib/api/types";
import { cn } from "@/lib/utils";

const FONT_OPTIONS: BrandFontFamily[] = ["DejaVu Sans", "DejaVu Serif", "DejaVu Sans Mono"];
const ANCHOR_OPTIONS: Array<{ value: BrandAnchor; label: string }> = [
  { value: "center", label: "Center" },
  { value: "top", label: "Top center" },
  { value: "bottom", label: "Bottom center" },
  { value: "top_left", label: "Top left" },
  { value: "top_right", label: "Top right" },
  { value: "bottom_left", label: "Bottom left" },
  { value: "bottom_right", label: "Bottom right" },
];
const IMAGE_TYPES = ".png,.jpg,.jpeg,.webp";
const VIDEO_TYPES = ".mp4,.mov,.webm,.m4v";
const MAX_IMAGE_BYTES = 10 * 1024 * 1024;
const MAX_VIDEO_BYTES = 200 * 1024 * 1024;

interface Draft {
  name: string;
  colors: BrandColors;
  fonts: BrandFonts;
  captionStyle: BrandCaptionStyle;
  textPosition: BrandTextPosition;
  logo: BrandOverlaySlot;
  watermark: BrandOverlaySlot;
  introOutro: BrandIntroOutro;
  defaultFormat: BrandDefaultFormat;
  editingStyle: BrandEditingStyle;
}

function toDraft(kit: BrandKit): Draft {
  return {
    name: kit.name,
    colors: { ...kit.colors },
    fonts: { ...kit.fonts },
    captionStyle: { ...kit.caption_style },
    textPosition: { ...kit.text_position },
    logo: { ...kit.logo, position: { ...kit.logo.position } },
    watermark: { ...kit.watermark, position: { ...kit.watermark.position } },
    introOutro: { ...kit.intro_outro },
    defaultFormat: { ...kit.default_format },
    editingStyle: { ...kit.editing_style },
  };
}

function formatBytes(bytes: number | null): string {
  if (bytes === null || !Number.isFinite(bytes)) return "—";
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

function Field({
  label,
  children,
  hint,
}: {
  label: string;
  children: React.ReactNode;
  hint?: string;
}) {
  return (
    <label className="block space-y-1">
      <span className="block text-[11px] font-medium uppercase tracking-[0.12em] text-zinc-500">
        {label}
      </span>
      {children}
      {hint && <span className="block text-[10px] text-muted-foreground">{hint}</span>}
    </label>
  );
}

function ColorField({
  label,
  value,
  onChange,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
}) {
  return (
    <Field label={label}>
      <div className="flex items-center gap-2">
        <input
          type="color"
          value={value}
          aria-label={`${label} color`}
          onChange={(event) => onChange(event.target.value)}
          className="h-8 w-9 cursor-pointer rounded-lg border border-white/[0.08] bg-transparent p-0.5"
        />
        <Input
          aria-label={`${label} hex`}
          value={value}
          onChange={(event) => onChange(event.target.value)}
          className="h-8 flex-1 border-white/[0.08] bg-white/[0.03] font-mono text-xs"
        />
      </div>
    </Field>
  );
}

function Section({
  title,
  description,
  children,
  className,
}: {
  title: string;
  description?: string;
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <Card className={cn("gap-0 border-white/[0.07] bg-card/60 p-4", className)}>
      <div>
        <h2 className="text-sm font-medium text-zinc-100">{title}</h2>
        {description && (
          <p className="mt-0.5 text-xs leading-relaxed text-muted-foreground">{description}</p>
        )}
      </div>
      <div className="mt-3 space-y-3">{children}</div>
    </Card>
  );
}

function AnchorSelect({
  value,
  onChange,
  label = "Anchor",
}: {
  value: BrandAnchor;
  onChange: (anchor: BrandAnchor) => void;
  label?: string;
}) {
  return (
    <Field label={label}>
      <select
        value={value}
        onChange={(event) => onChange(event.target.value as BrandAnchor)}
        className="h-8 w-full rounded-lg border border-white/[0.08] bg-[#141414] px-2 text-xs text-zinc-100 outline-none focus:border-violet-400/40"
      >
        {ANCHOR_OPTIONS.map((option) => (
          <option key={option.value} value={option.value}>
            {option.label}
          </option>
        ))}
      </select>
    </Field>
  );
}

function AssetPreview({ asset }: { asset: BrandAsset }) {
  if (asset.kind === "logo" || asset.kind === "watermark") {
    return (
      // eslint-disable-next-line @next/next/no-img-element -- authenticated brand asset route
      <img
        src={`/api/brand-assets/${asset.id}`}
        alt={asset.name}
        className="h-12 w-12 rounded-md border border-white/[0.08] bg-black/40 object-contain"
      />
    );
  }
  return (
    <span className="grid h-12 w-12 place-items-center rounded-md border border-white/[0.08] bg-black/40 text-violet-300">
      <Film className="size-4" />
    </span>
  );
}

export function BrandKitView({
  initialKits,
  initialError,
  storageReady,
}: {
  initialKits: BrandKit[];
  initialError: string | null;
  storageReady: boolean;
}) {
  const firstKit = initialKits.find((kit) => kit.is_default) ?? initialKits[0] ?? null;
  const [kits, setKits] = useState<BrandKit[]>(initialKits);
  const [selectedId, setSelectedId] = useState<string | null>(firstKit?.id ?? null);
  const selected = kits.find((kit) => kit.id === selectedId) ?? null;
  const [draft, setDraft] = useState<Draft | null>(() =>
    firstKit ? toDraft(firstKit) : null,
  );
  const [creating, setCreating] = useState(false);
  const [saving, setSaving] = useState(false);
  const [settingDefault, setSettingDefault] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [uploadingKey, setUploadingKey] = useState<string | null>(null);
  const [assetBusyId, setAssetBusyId] = useState<string | null>(null);

  function selectKit(kit: BrandKit) {
    setSelectedId(kit.id);
    setDraft(toDraft(kit));
  }

  function updateDraft(updater: (previous: Draft) => Draft) {
    setDraft((previous) => (previous ? updater(previous) : previous));
  }

  function replaceKit(updated: BrandKit) {
    setKits((previous) => previous.map((kit) => (kit.id === updated.id ? updated : kit)));
  }

  async function refreshKits() {
    const listed = await listBrandKits();
    if (listed.ok) {
      setKits(listed.data.items);
      return listed.data.items;
    }
    toast.error(listed.error);
    return null;
  }

  async function handleCreate() {
    setCreating(true);
    const result = await createBrandKit({
      name: kits.length === 0 ? "Brand kit" : `Brand kit ${kits.length + 1}`,
      isDefault: kits.length === 0,
    });
    setCreating(false);
    if (!result.ok) {
      toast.error(result.error);
      return;
    }
    setKits((previous) => [...previous, result.data]);
    setSelectedId(result.data.id);
    setDraft(toDraft(result.data));
    toast.success("Brand kit created.");
  }

  async function handleSave() {
    if (!selected || !draft || saving) return;
    if (!draft.name.trim()) {
      toast.error("Enter a brand kit name.");
      return;
    }
    setSaving(true);
    const result = await updateBrandKit(selected.id, {
      name: draft.name,
      colors: draft.colors,
      fonts: draft.fonts,
      captionStyle: draft.captionStyle,
      textPosition: draft.textPosition,
      logo: draft.logo,
      watermark: draft.watermark,
      introOutro: draft.introOutro,
      defaultFormat: draft.defaultFormat,
      editingStyle: draft.editingStyle,
    });
    setSaving(false);
    if (!result.ok) {
      toast.error(result.error);
      return;
    }
    replaceKit(result.data);
    setDraft(toDraft(result.data));
    toast.success("Brand kit saved.");
  }

  async function handleSetDefault() {
    if (!selected || settingDefault) return;
    setSettingDefault(true);
    const result = await updateBrandKit(selected.id, { isDefault: true });
    setSettingDefault(false);
    if (!result.ok) {
      toast.error(result.error);
      return;
    }
    setKits((previous) =>
      previous.map((kit) =>
        kit.id === result.data.id
          ? result.data
          : { ...kit, is_default: false },
      ),
    );
    toast.success("Default brand kit updated.");
  }

  async function confirmDelete() {
    if (!selected || deleting) return;
    setDeleting(true);
    const targetId = selected.id;
    const result = await deleteBrandKit(targetId);
    setDeleting(false);
    if (!result.ok) {
      toast.error(result.error);
      return;
    }
    setDeleteOpen(false);
    const remaining = kits.filter((kit) => kit.id !== targetId);
    setKits(remaining);
    const next = remaining[0] ?? null;
    setSelectedId(next?.id ?? null);
    setDraft(next ? toDraft(next) : null);
    toast.success("Brand kit deleted.");
  }

  async function uploadAsset(
    kind: "logo" | "watermark" | "intro" | "outro",
    file: File,
  ) {
    if (!selected || !draft) return;
    if (!storageReady) {
      toast.error("File storage is not configured on the backend.");
      return;
    }
    const isImage = kind === "logo" || kind === "watermark";
    const maxBytes = isImage ? MAX_IMAGE_BYTES : MAX_VIDEO_BYTES;
    if (file.size > maxBytes) {
      toast.error(
        `${isImage ? "Image" : "Video"} files must be ${isImage ? "10 MB" : "200 MB"} or smaller.`,
      );
      return;
    }
    setUploadingKey(kind);
    try {
      const created = await createBrandAssetUpload(selected.id, {
        kind,
        filename: file.name,
        sizeBytes: file.size,
        mimeType: file.type || undefined,
      });
      if (!created.ok) throw new Error(created.error);
      const { asset, upload } = created.data;
      await new Promise<void>((resolve, reject) => {
        const xhr = new XMLHttpRequest();
        xhr.open(upload.method || "PUT", upload.url, true);
        xhr.onload = () => {
          if (xhr.status >= 200 && xhr.status < 300) resolve();
          else if (xhr.status === 413) reject(new Error("The file is too large for storage."));
          else reject(new Error(`The storage upload failed (status ${xhr.status}).`));
        };
        xhr.onerror = () =>
          reject(new Error("The upload failed. Check your connection and try again."));
        xhr.send(file);
      });
      const completed = await completeBrandAssetUpload(selected.id, asset.id);
      if (!completed.ok) throw new Error(completed.error);
      await refreshKits();
      updateDraft((previous) => {
        if (kind === "logo") {
          return { ...previous, logo: { ...previous.logo, asset_id: asset.id, enabled: true } };
        }
        if (kind === "watermark") {
          return {
            ...previous,
            watermark: { ...previous.watermark, asset_id: asset.id, enabled: true },
          };
        }
        if (kind === "intro") {
          return {
            ...previous,
            introOutro: { ...previous.introOutro, intro_asset_id: asset.id, use_intro: true },
          };
        }
        return {
          ...previous,
          introOutro: { ...previous.introOutro, outro_asset_id: asset.id, use_outro: true },
        };
      });
      toast.success(`${file.name} uploaded. Save changes to use it.`);
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "The upload failed.");
    } finally {
      setUploadingKey(null);
    }
  }

  async function removeAsset(asset: BrandAsset) {
    if (!selected) return;
    setAssetBusyId(asset.id);
    const result = await deleteBrandAsset(selected.id, asset.id);
    setAssetBusyId(null);
    if (!result.ok) {
      toast.error(result.error);
      return;
    }
    await refreshKits();
    updateDraft((previous) => {
      let next = previous;
      if (previous.logo.asset_id === asset.id) {
        next = { ...next, logo: { ...next.logo, asset_id: null, enabled: false } };
      }
      if (previous.watermark.asset_id === asset.id) {
        next = {
          ...next,
          watermark: { ...next.watermark, asset_id: null, enabled: false },
        };
      }
      if (previous.introOutro.intro_asset_id === asset.id) {
        next = {
          ...next,
          introOutro: { ...next.introOutro, intro_asset_id: null, use_intro: false },
        };
      }
      if (previous.introOutro.outro_asset_id === asset.id) {
        next = {
          ...next,
          introOutro: { ...next.introOutro, outro_asset_id: null, use_outro: false },
        };
      }
      return next;
    });
    toast.success("Asset removed.");
  }

  function renderAssetPicker(
    kind: "logo" | "watermark" | "intro" | "outro",
    slotId: string | null,
    onPick: (assetId: string | null) => void,
  ) {
    if (!selected) return null;
    const options = selected.assets.filter((asset) => asset.kind === kind);
    return (
      <div className="space-y-2">
        <div className="flex flex-wrap items-center gap-2">
          <select
            aria-label={`${kind} asset`}
            value={slotId ?? ""}
            onChange={(event) => onPick(event.target.value || null)}
            className="h-8 min-w-0 flex-1 rounded-lg border border-white/[0.08] bg-[#141414] px-2 text-xs text-zinc-100 outline-none focus:border-violet-400/40"
          >
            <option value="">No {kind} selected</option>
            {options.map((asset) => (
              <option key={asset.id} value={asset.id}>
                {asset.name}
              </option>
            ))}
          </select>
          <label
            className={cn(
              "inline-flex h-8 cursor-pointer items-center gap-1.5 rounded-lg border border-white/[0.08] bg-white/[0.04] px-2.5 text-xs text-zinc-200 transition-colors hover:bg-white/[0.08]",
              uploadingKey === kind && "pointer-events-none opacity-60",
            )}
          >
            {uploadingKey === kind ? (
              <Loader2 className="size-3 animate-spin" />
            ) : (
              <Upload className="size-3" />
            )}
            {uploadingKey === kind ? "Uploading…" : `Upload ${kind}`}
            <input
              type="file"
              accept={kind === "logo" || kind === "watermark" ? IMAGE_TYPES : VIDEO_TYPES}
              className="hidden"
              aria-label={`Upload ${kind} file`}
              onChange={(event) => {
                const file = event.target.files?.[0];
                event.target.value = "";
                if (file) void uploadAsset(kind, file);
              }}
            />
          </label>
        </div>
        {options.length > 0 && (
          <div className="space-y-1.5">
            {options.map((asset) => (
              <div
                key={asset.id}
                className="flex items-center gap-2 rounded-lg border border-white/[0.06] bg-white/[0.02] p-1.5"
              >
                <AssetPreview asset={asset} />
                <div className="min-w-0 flex-1">
                  <p className="truncate text-xs text-zinc-200">{asset.name}</p>
                  <p className="text-[10px] text-muted-foreground">{formatBytes(asset.size_bytes)}</p>
                </div>
                <Button
                  size="icon"
                  variant="ghost"
                  aria-label={`Delete asset ${asset.name}`}
                  className="size-7 shrink-0 text-zinc-400 hover:bg-red-500/10 hover:text-red-300"
                  disabled={assetBusyId === asset.id}
                  onClick={() => void removeAsset(asset)}
                >
                  {assetBusyId === asset.id ? (
                    <Loader2 className="size-3.5 animate-spin" />
                  ) : (
                    <Trash2 className="size-3.5" />
                  )}
                </Button>
              </div>
            ))}
          </div>
        )}
        <p className="text-[10px] text-muted-foreground">
          {kind === "logo" || kind === "watermark"
            ? "PNG, JPG or WebP up to 10 MB. Transparent PNG works best."
            : "MP4, MOV, WebM or M4V up to 200 MB. Videos are trimmed to 15 seconds."}
        </p>
      </div>
    );
  }

  const overlayEditor = (
    title: string,
    description: string,
    kind: "logo" | "watermark",
    slot: BrandOverlaySlot,
    onChange: (slot: BrandOverlaySlot) => void,
  ) => (
    <Section title={title} description={description}>
      {renderAssetPicker(kind, slot.asset_id, (assetId) =>
        onChange({ ...slot, asset_id: assetId, enabled: assetId ? true : slot.enabled }),
      )}
      <div className="flex flex-wrap items-center gap-3">
        <label className="inline-flex items-center gap-2 text-xs text-zinc-300">
          <input
            type="checkbox"
            checked={slot.enabled}
            onChange={(event) => onChange({ ...slot, enabled: event.target.checked })}
            className="size-3.5 accent-violet-500"
          />
          Show {kind} in renders
        </label>
        <div className="min-w-[130px] flex-1">
          <Field label="Width">
            <input
              type="range"
              min={0.04}
              max={0.6}
              step={0.01}
              value={slot.width}
              aria-label={`${kind} width`}
              onChange={(event) => onChange({ ...slot, width: Number(event.target.value) })}
              className="w-full accent-violet-500"
            />
            <span className="text-[10px] text-muted-foreground">
              {Math.round(slot.width * 100)}% of canvas width
            </span>
          </Field>
        </div>
        <div className="min-w-[130px] flex-1">
          <Field label="Opacity">
            <input
              type="range"
              min={0.1}
              max={1}
              step={0.05}
              value={slot.opacity}
              aria-label={`${kind} opacity`}
              onChange={(event) => onChange({ ...slot, opacity: Number(event.target.value) })}
              className="w-full accent-violet-500"
            />
            <span className="text-[10px] text-muted-foreground">
              {Math.round(slot.opacity * 100)}%
            </span>
          </Field>
        </div>
      </div>
      <div className="grid gap-2 sm:grid-cols-3">
        <AnchorSelect
          value={slot.position.anchor}
          onChange={(anchor) => onChange({ ...slot, position: { ...slot.position, anchor } })}
        />
        <Field label="X position">
          <Input
            type="number"
            min={0}
            max={1}
            step={0.01}
            value={slot.position.x}
            aria-label={`${kind} x position`}
            onChange={(event) =>
              onChange({
                ...slot,
                position: { ...slot.position, x: Number(event.target.value) || 0 },
              })
            }
            className="h-8 border-white/[0.08] bg-white/[0.03] text-xs"
          />
        </Field>
        <Field label="Y position">
          <Input
            type="number"
            min={0}
            max={1}
            step={0.01}
            value={slot.position.y}
            aria-label={`${kind} y position`}
            onChange={(event) =>
              onChange({
                ...slot,
                position: { ...slot.position, y: Number(event.target.value) || 0 },
              })
            }
            className="h-8 border-white/[0.08] bg-white/[0.03] text-xs"
          />
        </Field>
      </div>
    </Section>
  );

  return (
    <div className="space-y-4">
      {!storageReady && (
        <div className="flex items-start gap-3 rounded-xl border border-amber-400/20 bg-amber-500/[0.06] px-4 py-3 text-sm">
          <CircleAlert className="mt-0.5 size-4 shrink-0 text-amber-300" />
          <div className="space-y-1">
            <p className="font-medium text-amber-100">File storage is not configured</p>
            <p className="text-xs leading-relaxed text-amber-200/80">
              You can edit brand settings. Uploading a logo, watermark, intro or outro
              needs SUPABASE_SECRET_KEY on the backend.
            </p>
          </div>
        </div>
      )}
      {initialError && (
        <div className="flex items-start gap-3 rounded-xl border border-red-400/20 bg-red-500/[0.07] px-4 py-3 text-sm">
          <CircleAlert className="mt-0.5 size-4 shrink-0 text-red-300" />
          <div className="space-y-1">
            <p className="font-medium text-red-100">Could not load brand kits</p>
            <p className="text-xs leading-relaxed text-red-200/80">{initialError}</p>
          </div>
        </div>
      )}

      <div className="grid gap-5 lg:grid-cols-[280px_minmax(0,1fr)]">
        <aside className="min-w-0 space-y-3">
          <div className="flex items-center justify-between px-1">
            <p className="text-[11px] font-semibold uppercase tracking-[0.16em] text-zinc-500">
              Brand kits
            </p>
            <span className="text-[11px] text-muted-foreground">{kits.length}</span>
          </div>
          <Button
            size="sm"
            className="h-8 w-full gap-1.5 bg-zinc-50 text-zinc-950 hover:bg-zinc-200"
            disabled={creating}
            onClick={() => void handleCreate()}
          >
            {creating ? <Loader2 className="size-3.5 animate-spin" /> : <Plus className="size-3.5" />}
            New brand kit
          </Button>
          {kits.length === 0 ? (
            <div className="rounded-xl border border-dashed border-white/[0.1] bg-white/[0.02] px-3 py-5 text-center text-xs leading-relaxed text-muted-foreground">
              No brand kits yet. Create the first kit to apply your colors, captions and
              logo to renders.
            </div>
          ) : (
            <div className="space-y-2">
              {kits.map((kit) => {
                const active = kit.id === selectedId;
                return (
                  <button
                    key={kit.id}
                    type="button"
                    onClick={() => selectKit(kit)}
                    aria-pressed={active}
                    className={cn(
                      "flex w-full cursor-pointer items-center gap-2.5 rounded-xl border p-3 text-left transition-colors",
                      active
                        ? "border-violet-400/30 bg-violet-500/[0.06]"
                        : "border-white/[0.07] bg-card/60 hover:border-white/[0.14]",
                    )}
                  >
                    <span
                      className="grid size-9 shrink-0 place-items-center rounded-lg border border-white/[0.08]"
                      style={{ background: kit.colors.background, color: kit.colors.highlight }}
                    >
                      <Palette className="size-4" />
                    </span>
                    <span className="min-w-0 flex-1">
                      <span className="block truncate text-sm font-medium text-zinc-100">
                        {kit.name}
                      </span>
                      <span className="mt-0.5 flex items-center gap-1.5 text-[11px] text-muted-foreground">
                        {kit.default_format.aspect_ratio}
                        {kit.is_default && (
                          <Badge className="border border-amber-400/25 bg-amber-500/15 px-1.5 py-0 text-[10px] text-amber-200">
                            Default
                          </Badge>
                        )}
                      </span>
                    </span>
                  </button>
                );
              })}
            </div>
          )}
          <div className="rounded-xl border border-white/[0.06] bg-white/[0.02] p-3 text-[11px] leading-relaxed text-muted-foreground">
            The default kit is applied to new content drafts automatically. In Content,
            use the Production Studio to apply a kit or change clips, captions and
            transitions.
            <Link
              href="/content"
              className="mt-2 inline-flex items-center gap-1 text-violet-300 hover:text-violet-200"
            >
              Open Content <ArrowRight className="size-3" />
            </Link>
          </div>
        </aside>

        <section className="min-w-0 space-y-4">
          {!draft || !selected ? (
            <div className="rounded-2xl border border-dashed border-white/[0.1] bg-card/50 px-6 py-16 text-center">
              <div className="mx-auto flex max-w-md flex-col items-center gap-3">
                <div className="grid size-12 place-items-center rounded-2xl border border-white/[0.08] bg-white/[0.03] text-violet-300">
                  <Palette className="size-5" />
                </div>
                <h2 className="text-base font-medium text-zinc-100">No brand kit selected</h2>
                <p className="text-sm leading-relaxed text-muted-foreground">
                  Create a brand kit to set colors, caption style, logo, watermark,
                  intro/outro and the default video format.
                </p>
              </div>
            </div>
          ) : (
            <>
              <Card className="gap-0 border-white/[0.07] bg-card/60 p-4">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="min-w-0 flex-1 basis-56">
                    <div className="flex flex-wrap items-center gap-2">
                      <Badge className="border border-white/[0.08] bg-white/[0.03] text-[11px] text-zinc-300">
                        {draft.defaultFormat.aspect_ratio} · {draft.defaultFormat.fps} fps
                      </Badge>
                      {selected.is_default && (
                        <Badge className="border border-amber-400/25 bg-amber-500/15 text-[11px] text-amber-200">
                          Default kit
                        </Badge>
                      )}
                    </div>
                    <Input
                      aria-label="Brand kit name"
                      value={draft.name}
                      onChange={(event) => updateDraft((prev) => ({ ...prev, name: event.target.value }))}
                      className="mt-2 h-8 max-w-sm border-white/[0.08] bg-white/[0.03] text-sm"
                    />
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    <Button
                      size="sm"
                      className="h-8 gap-1.5 bg-zinc-50 text-zinc-950 hover:bg-zinc-200"
                      disabled={saving}
                      onClick={() => void handleSave()}
                    >
                      {saving ? <Loader2 className="size-3.5 animate-spin" /> : <Save className="size-3.5" />}
                      Save changes
                    </Button>
                    {!selected.is_default && (
                      <Button
                        size="sm"
                        variant="secondary"
                        className="h-8 gap-1.5"
                        disabled={settingDefault}
                        onClick={() => void handleSetDefault()}
                      >
                        {settingDefault ? (
                          <Loader2 className="size-3.5 animate-spin" />
                        ) : (
                          <Star className="size-3.5" />
                        )}
                        Set default
                      </Button>
                    )}
                    <Button
                      size="icon"
                      variant="ghost"
                      aria-label="Delete brand kit"
                      className="size-8 shrink-0 text-zinc-400 hover:bg-red-500/10 hover:text-red-300"
                      onClick={() => setDeleteOpen(true)}
                    >
                      <Trash2 className="size-4" />
                    </Button>
                  </div>
                </div>
                <div className="mt-3 rounded-lg border border-white/[0.06] bg-black/30 p-3">
                  <p
                    className="text-center text-sm font-extrabold tracking-tight"
                    style={{
                      color: draft.captionStyle.preset === "word_highlight" ? draft.captionStyle.highlight_color : draft.captionStyle.color,
                      background: draft.captionStyle.preset === "bold_block" ? draft.captionStyle.background : "transparent",
                      fontFamily: `${draft.captionStyle.font_family}, sans-serif`,
                      display: "inline-block",
                      padding: draft.captionStyle.preset === "bold_block" ? "2px 8px" : 0,
                      borderRadius: 4,
                    }}
                  >
                    {draft.captionStyle.uppercase ? "YOUR CAPTION STYLE" : "Your caption style"}
                  </p>
                  <p className="mt-1.5 text-center text-[10px] text-muted-foreground">
                    Preview · {draft.captionStyle.preset.replace("_", " ")} ·{" "}
                    {draft.captionStyle.font_size}px · {draft.editingStyle.default_transition}
                  </p>
                </div>
              </Card>

              <div className="grid gap-4 lg:grid-cols-2">
                <Section title="Colors" description="Brand palette used for highlights and captions.">
                  <div className="grid gap-3 sm:grid-cols-2">
                    {(
                      [
                        ["primary", "Primary"],
                        ["secondary", "Secondary"],
                        ["background", "Background"],
                        ["text", "Text"],
                        ["highlight", "Highlight"],
                      ] as Array<[keyof BrandColors, string]>
                    ).map(([key, label]) => (
                      <ColorField
                        key={key}
                        label={label}
                        value={draft.colors[key]}
                        onChange={(value) =>
                          updateDraft((prev) => ({
                            ...prev,
                            colors: { ...prev.colors, [key]: value },
                          }))
                        }
                      />
                    ))}
                  </div>
                </Section>

                <Section title="Fonts" description="Bundled open-source DejaVu fonts. No font upload needed.">
                  <div className="grid gap-3 sm:grid-cols-3">
                    {(
                      [
                        ["heading", "Heading"],
                        ["body", "Body"],
                        ["caption", "Caption"],
                      ] as Array<[keyof BrandFonts, string]>
                    ).map(([key, label]) => (
                      <Field key={key} label={label}>
                        <select
                          aria-label={`${label} font`}
                          value={draft.fonts[key]}
                          onChange={(event) =>
                            updateDraft((prev) => ({
                              ...prev,
                              fonts: { ...prev.fonts, [key]: event.target.value as BrandFontFamily },
                            }))
                          }
                          className="h-8 w-full rounded-lg border border-white/[0.08] bg-[#141414] px-2 text-xs text-zinc-100 outline-none focus:border-violet-400/40"
                        >
                          {FONT_OPTIONS.map((font) => (
                            <option key={font} value={font}>
                              {font}
                            </option>
                          ))}
                        </select>
                      </Field>
                    ))}
                  </div>
                </Section>

                <Section
                  title="Caption style"
                  description="Burned into renders with FFmpeg (ASS). Bold block uses a background box; word highlight uses the highlight color."
                  className="lg:col-span-2"
                >
                  <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
                    <Field label="Preset">
                      <select
                        aria-label="Caption preset"
                        value={draft.captionStyle.preset}
                        onChange={(event) =>
                          updateDraft((prev) => ({
                            ...prev,
                            captionStyle: { ...prev.captionStyle, preset: event.target.value as BrandCaptionStyle["preset"] },
                          }))
                        }
                        className="h-8 w-full rounded-lg border border-white/[0.08] bg-[#141414] px-2 text-xs text-zinc-100 outline-none focus:border-violet-400/40"
                      >
                        <option value="bold_block">Bold block</option>
                        <option value="word_highlight">Word highlight</option>
                        <option value="minimal">Minimal outline</option>
                        <option value="none">Off (no captions)</option>
                      </select>
                    </Field>
                    <Field label="Font">
                      <select
                        aria-label="Caption font"
                        value={draft.captionStyle.font_family}
                        onChange={(event) =>
                          updateDraft((prev) => ({
                            ...prev,
                            captionStyle: {
                              ...prev.captionStyle,
                              font_family: event.target.value as BrandFontFamily,
                            },
                          }))
                        }
                        className="h-8 w-full rounded-lg border border-white/[0.08] bg-[#141414] px-2 text-xs text-zinc-100 outline-none focus:border-violet-400/40"
                      >
                        {FONT_OPTIONS.map((font) => (
                          <option key={font} value={font}>
                            {font}
                          </option>
                        ))}
                      </select>
                    </Field>
                    <Field label="Font size (1080px wide)">
                      <Input
                        type="number"
                        min={8}
                        max={200}
                        value={draft.captionStyle.font_size}
                        aria-label="Caption font size"
                        onChange={(event) =>
                          updateDraft((prev) => ({
                            ...prev,
                            captionStyle: {
                              ...prev.captionStyle,
                              font_size: Number(event.target.value) || 64,
                            },
                          }))
                        }
                        className="h-8 border-white/[0.08] bg-white/[0.03] text-xs"
                      />
                    </Field>
                    <Field label="Weight">
                      <select
                        aria-label="Caption font weight"
                        value={draft.captionStyle.font_weight}
                        onChange={(event) =>
                          updateDraft((prev) => ({
                            ...prev,
                            captionStyle: {
                              ...prev.captionStyle,
                              font_weight: Number(event.target.value),
                            },
                          }))
                        }
                        className="h-8 w-full rounded-lg border border-white/[0.08] bg-[#141414] px-2 text-xs text-zinc-100 outline-none focus:border-violet-400/40"
                      >
                        <option value={400}>Regular (400)</option>
                        <option value={600}>Semi-bold (600)</option>
                        <option value={700}>Bold (700)</option>
                        <option value={800}>Extra bold (800)</option>
                        <option value={900}>Black (900)</option>
                      </select>
                    </Field>
                    <ColorField
                      label="Caption color"
                      value={draft.captionStyle.color}
                      onChange={(value) =>
                        updateDraft((prev) => ({
                          ...prev,
                          captionStyle: { ...prev.captionStyle, color: value },
                        }))
                      }
                    />
                    <ColorField
                      label="Highlight color"
                      value={draft.captionStyle.highlight_color}
                      onChange={(value) =>
                        updateDraft((prev) => ({
                          ...prev,
                          captionStyle: { ...prev.captionStyle, highlight_color: value },
                        }))
                      }
                    />
                    <ColorField
                      label="Stroke color"
                      value={draft.captionStyle.stroke_color}
                      onChange={(value) =>
                        updateDraft((prev) => ({
                          ...prev,
                          captionStyle: { ...prev.captionStyle, stroke_color: value },
                        }))
                      }
                    />
                    <ColorField
                      label="Box background"
                      value={draft.captionStyle.background}
                      onChange={(value) =>
                        updateDraft((prev) => ({
                          ...prev,
                          captionStyle: { ...prev.captionStyle, background: value },
                        }))
                      }
                    />
                    <Field label="Stroke width">
                      <Input
                        type="number"
                        min={0}
                        max={20}
                        value={draft.captionStyle.stroke_width}
                        aria-label="Caption stroke width"
                        onChange={(event) =>
                          updateDraft((prev) => ({
                            ...prev,
                            captionStyle: {
                              ...prev.captionStyle,
                              stroke_width: Number(event.target.value) || 0,
                            },
                          }))
                        }
                        className="h-8 border-white/[0.08] bg-white/[0.03] text-xs"
                      />
                    </Field>
                    <Field label="Max words per line">
                      <Input
                        type="number"
                        min={1}
                        max={8}
                        value={draft.captionStyle.max_words_per_line}
                        aria-label="Max words per line"
                        onChange={(event) =>
                          updateDraft((prev) => ({
                            ...prev,
                            captionStyle: {
                              ...prev.captionStyle,
                              max_words_per_line: Number(event.target.value) || 3,
                            },
                          }))
                        }
                        className="h-8 border-white/[0.08] bg-white/[0.03] text-xs"
                      />
                    </Field>
                    <label className="flex items-end gap-2 pb-1.5 text-xs text-zinc-300">
                      <input
                        type="checkbox"
                        checked={draft.captionStyle.uppercase}
                        onChange={(event) =>
                          updateDraft((prev) => ({
                            ...prev,
                            captionStyle: { ...prev.captionStyle, uppercase: event.target.checked },
                          }))
                        }
                        className="size-3.5 accent-violet-500"
                      />
                      Uppercase captions
                    </label>
                  </div>
                  <div className="grid gap-3 sm:grid-cols-3">
                    <AnchorSelect
                      label="Caption anchor"
                      value={draft.textPosition.anchor}
                      onChange={(anchor) =>
                        updateDraft((prev) => ({
                          ...prev,
                          textPosition: { ...prev.textPosition, anchor },
                        }))
                      }
                    />
                    <Field label="Text X position">
                      <Input
                        type="number"
                        min={0}
                        max={1}
                        step={0.01}
                        value={draft.textPosition.x}
                        aria-label="Text x position"
                        onChange={(event) =>
                          updateDraft((prev) => ({
                            ...prev,
                            textPosition: {
                              ...prev.textPosition,
                              x: Number(event.target.value) || 0,
                            },
                          }))
                        }
                        className="h-8 border-white/[0.08] bg-white/[0.03] text-xs"
                      />
                    </Field>
                    <Field label="Text Y position">
                      <Input
                        type="number"
                        min={0}
                        max={1}
                        step={0.01}
                        value={draft.textPosition.y}
                        aria-label="Text y position"
                        onChange={(event) =>
                          updateDraft((prev) => ({
                            ...prev,
                            textPosition: {
                              ...prev.textPosition,
                              y: Number(event.target.value) || 0,
                            },
                          }))
                        }
                        className="h-8 border-white/[0.08] bg-white/[0.03] text-xs"
                      />
                    </Field>
                  </div>
                </Section>

                {overlayEditor(
                  "Logo",
                  "Shown over the whole video at the position you choose.",
                  "logo",
                  draft.logo,
                  (slot) => updateDraft((prev) => ({ ...prev, logo: slot })),
                )}
                {overlayEditor(
                  "Watermark",
                  "Small mark over the video, usually in a corner.",
                  "watermark",
                  draft.watermark,
                  (slot) => updateDraft((prev) => ({ ...prev, watermark: slot })),
                )}

                <Section
                  title="Intro and outro"
                  description="Optional videos added before and after the timeline. Each is trimmed to 15 seconds."
                >
                  <div className="space-y-3">
                    <div className="space-y-2">
                      <div className="flex items-center justify-between">
                        <p className="text-xs font-medium text-zinc-200">Intro video</p>
                        <label className="inline-flex items-center gap-1.5 text-[11px] text-zinc-300">
                          <input
                            type="checkbox"
                            checked={draft.introOutro.use_intro}
                            onChange={(event) =>
                              updateDraft((prev) => ({
                                ...prev,
                                introOutro: { ...prev.introOutro, use_intro: event.target.checked },
                              }))
                            }
                            className="size-3.5 accent-violet-500"
                          />
                          Use intro
                        </label>
                      </div>
                      {renderAssetPicker(
                        "intro",
                        draft.introOutro.intro_asset_id,
                        (assetId) =>
                          updateDraft((prev) => ({
                            ...prev,
                            introOutro: {
                              ...prev.introOutro,
                              intro_asset_id: assetId,
                              use_intro: assetId ? true : prev.introOutro.use_intro,
                            },
                          })),
                      )}
                    </div>
                    <div className="space-y-2 border-t border-white/[0.06] pt-3">
                      <div className="flex items-center justify-between">
                        <p className="text-xs font-medium text-zinc-200">Outro video</p>
                        <label className="inline-flex items-center gap-1.5 text-[11px] text-zinc-300">
                          <input
                            type="checkbox"
                            checked={draft.introOutro.use_outro}
                            onChange={(event) =>
                              updateDraft((prev) => ({
                                ...prev,
                                introOutro: { ...prev.introOutro, use_outro: event.target.checked },
                              }))
                            }
                            className="size-3.5 accent-violet-500"
                          />
                          Use outro
                        </label>
                      </div>
                      {renderAssetPicker(
                        "outro",
                        draft.introOutro.outro_asset_id,
                        (assetId) =>
                          updateDraft((prev) => ({
                            ...prev,
                            introOutro: {
                              ...prev.introOutro,
                              outro_asset_id: assetId,
                              use_outro: assetId ? true : prev.introOutro.use_outro,
                            },
                          })),
                      )}
                    </div>
                    {selected.assets.length === 0 && (
                      <p className="flex items-start gap-1.5 text-[11px] leading-relaxed text-muted-foreground">
                        <ImageIcon className="mt-0.5 size-3.5 shrink-0" />
                        Upload files with the buttons above. Intro/outro videos are added
                        around the timeline in preview and final renders.
                      </p>
                    )}
                  </div>
                </Section>

                <Section title="Default format" description="Canvas size for final renders of content using this kit.">
                  <div className="grid gap-3 sm:grid-cols-2">
                    <Field label="Aspect ratio">
                      <select
                        aria-label="Default aspect ratio"
                        value={draft.defaultFormat.aspect_ratio}
                        onChange={(event) =>
                          updateDraft((prev) => ({
                            ...prev,
                            defaultFormat: {
                              ...prev.defaultFormat,
                              aspect_ratio: event.target.value as BrandDefaultFormat["aspect_ratio"],
                            },
                          }))
                        }
                        className="h-8 w-full rounded-lg border border-white/[0.08] bg-[#141414] px-2 text-xs text-zinc-100 outline-none focus:border-violet-400/40"
                      >
                        <option value="9:16">9:16 · 1080 × 1920 (Reels, Shorts, TikTok)</option>
                        <option value="4:5">4:5 · 1080 × 1350 (Feed portrait)</option>
                        <option value="1:1">1:1 · 1080 × 1080 (Square)</option>
                        <option value="16:9">16:9 · 1920 × 1080 (Landscape)</option>
                      </select>
                    </Field>
                    <Field label="Frame rate">
                      <select
                        aria-label="Default frame rate"
                        value={draft.defaultFormat.fps}
                        onChange={(event) =>
                          updateDraft((prev) => ({
                            ...prev,
                            defaultFormat: { ...prev.defaultFormat, fps: Number(event.target.value) },
                          }))
                        }
                        className="h-8 w-full rounded-lg border border-white/[0.08] bg-[#141414] px-2 text-xs text-zinc-100 outline-none focus:border-violet-400/40"
                      >
                        <option value={24}>24 fps</option>
                        <option value={30}>30 fps</option>
                        <option value={60}>60 fps</option>
                      </select>
                    </Field>
                    <ColorField
                      label="Canvas background"
                      value={draft.defaultFormat.background}
                      onChange={(value) =>
                        updateDraft((prev) => ({
                          ...prev,
                          defaultFormat: { ...prev.defaultFormat, background: value },
                        }))
                      }
                    />
                  </div>
                </Section>

                <Section title="Editing style" description="Transition applied between clips when the kit is applied.">
                  <div className="grid gap-3 sm:grid-cols-2">
                    <Field label="Default transition">
                      <select
                        aria-label="Default transition"
                        value={draft.editingStyle.default_transition}
                        onChange={(event) =>
                          updateDraft((prev) => ({
                            ...prev,
                            editingStyle: {
                              ...prev.editingStyle,
                              default_transition: event.target.value as BrandEditingStyle["default_transition"],
                            },
                          }))
                        }
                        className="h-8 w-full rounded-lg border border-white/[0.08] bg-[#141414] px-2 text-xs text-zinc-100 outline-none focus:border-violet-400/40"
                      >
                        <option value="cut">Hard cut</option>
                        <option value="fade">Fade through black</option>
                      </select>
                    </Field>
                    <Field label="Fade duration (seconds)">
                      <Input
                        type="number"
                        min={0}
                        max={1}
                        step={0.05}
                        value={draft.editingStyle.transition_duration}
                        aria-label="Transition duration"
                        disabled={draft.editingStyle.default_transition !== "fade"}
                        onChange={(event) =>
                          updateDraft((prev) => ({
                            ...prev,
                            editingStyle: {
                              ...prev.editingStyle,
                              transition_duration: Number(event.target.value) || 0,
                            },
                          }))
                        }
                        className="h-8 border-white/[0.08] bg-white/[0.03] text-xs disabled:opacity-50"
                      />
                    </Field>
                  </div>
                  <p className="text-[11px] leading-relaxed text-muted-foreground">
                    Each clip also has its own transition control in the Production
                    Studio on the Content page. Applying the kit resets clips to this
                    default.
                  </p>
                </Section>
              </div>
            </>
          )}
        </section>
      </div>

      <AlertDialog
        open={deleteOpen}
        onOpenChange={(open) => {
          if (!open && !deleting) setDeleteOpen(false);
        }}
      >
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>
              Delete “{selected?.name ?? "brand kit"}”?
            </AlertDialogTitle>
            <AlertDialogDescription>
              This removes the kit settings and its uploaded logo, watermark, intro and
              outro files. Content items using it lose the Brand Kit link. Existing
              renders stay. This action cannot be undone.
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
              Delete brand kit
            </Button>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}
