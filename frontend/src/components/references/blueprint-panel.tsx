"use client";

import { useEffect, useState, type ReactNode } from "react";
import { useRouter } from "next/navigation";
import { toast } from "sonner";
import {
  ArrowRight,
  BookmarkCheck,
  BookmarkPlus,
  Check,
  ChevronDown,
  ChevronRight,
  Clock,
  Layers,
  Loader2,
  MessageSquareText,
  Pencil,
  Sparkles,
  Type,
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { updateBlueprint } from "@/lib/actions/references";
import { saveItem } from "@/lib/actions/saved";
import { getStyleRecipe } from "@/lib/actions/styles";
import type {
  BlueprintSegment,
  EditBlueprint,
  StyleRecipe,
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

const ROLE_DOT: Record<string, string> = {
  hook: "bg-amber-400",
  context: "bg-sky-400",
  problem: "bg-rose-400",
  proof: "bg-emerald-400",
  insight: "bg-indigo-400",
  story: "bg-violet-400",
  cta: "bg-teal-400",
  transition: "bg-zinc-400",
  other: "bg-zinc-500",
};

const MOTION_LABELS: Record<string, string> = {
  static: "Static",
  handheld: "Handheld",
  push_in: "Push in",
  pull_out: "Pull out",
  pan_left: "Pan left",
  pan_right: "Pan right",
  tilt_up: "Tilt up",
  tilt_down: "Tilt down",
};

function roleKey(role: string): string {
  return role in ROLE_LABELS ? role : "other";
}

function roleLabel(role: string): string {
  return ROLE_LABELS[roleKey(role)];
}

function formatClock(seconds: number): string {
  const total = Math.round(Math.max(0, seconds) * 10) / 10;
  const minutes = Math.floor(total / 60);
  const rest = total - minutes * 60;
  return `${minutes}:${rest.toFixed(1).padStart(4, "0")}`;
}

function shotLabel(shot: string): string {
  return shot.replace(/_/g, " ");
}

function motionLabel(motion: string): string {
  return MOTION_LABELS[motion] ?? shotLabel(motion);
}

function framingText(segment: BlueprintSegment): string {
  const framing = segment.framing;
  const parts = [framing.subject === "unknown" ? "Subject unknown" : framing.subject];
  if (framing.screen_position !== "unknown") {
    parts.push(`${framing.screen_position} of frame`);
  }
  if (framing.headroom !== null && framing.headroom !== undefined) {
    parts.push(`headroom ${Math.round(framing.headroom * 100)}%`);
  }
  if (framing.face_coverage !== null && framing.face_coverage !== undefined) {
    parts.push(`face ${Math.round(framing.face_coverage * 100)}% of frame`);
  }
  return parts.join(" · ");
}

function Detail({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="rounded-lg border border-white/[0.06] bg-white/[0.02] px-3 py-2">
      <p className="text-[10px] font-semibold uppercase tracking-[0.14em] text-muted-foreground">
        {label}
      </p>
      <p className="mt-1 leading-relaxed text-zinc-300">{children}</p>
    </div>
  );
}

function RequirementRow({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex gap-2">
      <dt className="w-28 shrink-0 text-muted-foreground">{label}</dt>
      <dd className="min-w-0 flex-1 text-zinc-300">{value}</dd>
    </div>
  );
}

function SegmentDetails({ segment }: { segment: BlueprintSegment }) {
  const requirement = segment.replacement_requirement;
  const measured = segment.measured;
  const palette = Array.isArray(measured.palette) ? measured.palette : [];
  const beats = segment.audio.beat_markers ?? [];
  return (
    <div className="space-y-3 border-t border-white/[0.06] px-3.5 py-3 text-xs text-zinc-300">
      <div className="grid gap-2 sm:grid-cols-2">
        <Detail label="Framing">{framingText(segment)}</Detail>
        <Detail label="Camera">
          {motionLabel(segment.camera_motion.type)} · intensity{" "}
          {Math.round(segment.camera_motion.intensity * 100)}% · zoom{" "}
          {segment.zoom.start_scale.toFixed(2)} → {segment.zoom.end_scale.toFixed(2)}
        </Detail>
        <Detail label="Transitions">
          {segment.transition_in.type} in · {segment.transition_out.type} out
        </Detail>
        <Detail label="Audio">
          {segment.audio.speech ? "Speech" : "No speech"} ·{" "}
          {segment.audio.music ? "Background music or tone" : "No background audio"} ·{" "}
          {beats.length} {beats.length === 1 ? "beat" : "beats"}
        </Detail>
      </div>

      {segment.content.transcript && (
        <div>
          <p className="text-[10px] font-semibold uppercase tracking-[0.14em] text-muted-foreground">
            Transcript
          </p>
          <p className="mt-1 rounded-lg border border-white/[0.06] bg-white/[0.02] px-3 py-2 italic leading-relaxed text-zinc-400">
            “{segment.content.transcript}”
          </p>
        </div>
      )}

      {segment.on_screen_text.length > 0 && (
        <div>
          <p className="text-[10px] font-semibold uppercase tracking-[0.14em] text-muted-foreground">
            On-screen text · {segment.on_screen_text.length}
          </p>
          <ul className="mt-1.5 space-y-2">
            {segment.on_screen_text.map((text, index) => (
              <li
                key={`${index}-${text.text}`}
                className="rounded-lg border border-white/[0.06] bg-white/[0.02] p-2.5"
              >
                <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                  <span
                    className={cn(
                      "font-semibold tracking-wide",
                      text.font.uppercase ? "uppercase" : "normal-case",
                    )}
                    style={{ color: text.color }}
                  >
                    {text.text}
                  </span>
                  <span className="inline-flex items-center gap-1 text-[11px] text-zinc-500">
                    <Clock className="size-3" />
                    {formatClock(text.start_seconds)} – {formatClock(text.end_seconds)}
                  </span>
                  <span className="text-[11px] text-zinc-500">
                    · {text.role} · {shotLabel(text.animation)}
                  </span>
                </div>
                <div className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-muted-foreground">
                  <span className="inline-flex items-center gap-1">
                    <span
                      className="size-3 rounded-sm border border-white/20"
                      style={{ backgroundColor: text.color }}
                    />
                    {text.color}
                  </span>
                  {text.highlight_color && (
                    <span className="inline-flex items-center gap-1">
                      <span
                        className="size-3 rounded-sm border border-white/20"
                        style={{ backgroundColor: text.highlight_color }}
                      />
                      {text.highlight_color}
                    </span>
                  )}
                  <span>
                    {shotLabel(text.font.family_class)} ·{" "}
                    {text.font.uppercase ? "uppercase" : "mixed case"} · size{" "}
                    {Math.round(text.font.size_ratio * 100)}%
                  </span>
                  <span>
                    at {Math.round(text.position.x * 100)}% /{" "}
                    {Math.round(text.position.y * 100)}%
                  </span>
                </div>
              </li>
            ))}
          </ul>
        </div>
      )}

      <div>
        <p className="text-[10px] font-semibold uppercase tracking-[0.14em] text-muted-foreground">
          Replacement requirement
        </p>
        <dl className="mt-1.5 space-y-1">
          <RequirementRow label="Meaning query" value={requirement.semantic_query} />
          <RequirementRow label="Visual query" value={requirement.visual_query} />
          <RequirementRow
            label="Must include"
            value={
              requirement.must_include.length > 0
                ? requirement.must_include.join(", ")
                : "Nothing required"
            }
          />
          <RequirementRow
            label="Avoid"
            value={requirement.avoid.length > 0 ? requirement.avoid.join(", ") : "Nothing listed"}
          />
          <RequirementRow
            label="Target"
            value={`${requirement.orientation} · at least ${requirement.min_source_seconds.toFixed(1)} s · ${requirement.energy} energy`}
          />
        </dl>
      </div>

      <div>
        <p className="text-[10px] font-semibold uppercase tracking-[0.14em] text-muted-foreground">
          Measured from the video
        </p>
        <div className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1.5 text-[11px] text-muted-foreground">
          {palette.length > 0 && (
            <span className="inline-flex items-center gap-1">
              {palette.map((color) => (
                <span
                  key={color}
                  title={color}
                  className="size-3.5 rounded-sm border border-white/20"
                  style={{ backgroundColor: color }}
                />
              ))}
              palette
            </span>
          )}
          <span>
            brightness{" "}
            {typeof measured.brightness === "number"
              ? `${Math.round(measured.brightness * 100)}%`
              : "—"}
          </span>
          <span>
            motion{" "}
            {typeof measured.motion_energy === "number"
              ? `${Math.round(measured.motion_energy * 100)}%`
              : "—"}
          </span>
          <span>faces {measured.face_count ?? 0}</span>
          {measured.shot_scale && <span>scale {shotLabel(measured.shot_scale)}</span>}
        </div>
      </div>
    </div>
  );
}

function Metric({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <div className="rounded-xl border border-white/[0.06] bg-white/[0.02] px-3 py-2.5">
      <p className="text-[10px] font-semibold uppercase tracking-[0.14em] text-muted-foreground">
        {label}
      </p>
      <p className="mt-1 text-sm font-medium text-zinc-100">{value}</p>
      {hint && <p className="mt-0.5 text-[11px] text-muted-foreground">{hint}</p>}
    </div>
  );
}

export function BlueprintPanel({ blueprint }: { blueprint: EditBlueprint }) {
  const router = useRouter();
  const doc = blueprint.blueprint;
  const firstIndex = doc.segments[0]?.index ?? null;
  const [expanded, setExpanded] = useState<Record<number, boolean>>(() =>
    firstIndex === null ? {} : { [firstIndex]: true },
  );
  const [selectedIndex, setSelectedIndex] = useState<number | null>(null);
  // null means "show the saved name"; a string is an unsaved draft.
  const [renameDraft, setRenameDraft] = useState<string | null>(null);
  const [displayName, setDisplayName] = useState(blueprint.name);
  const [saving, setSaving] = useState(false);
  const [savingTemplate, setSavingTemplate] = useState(false);
  const [templateSaved, setTemplateSaved] = useState(false);
  const [recipeResult, setRecipeResult] = useState<{
    blueprintId: string;
    recipe: StyleRecipe | null;
    error: string | null;
  } | null>(null);

  useEffect(() => {
    let cancelled = false;
    void getStyleRecipe(blueprint.id).then((result) => {
      if (cancelled) return;
      setRecipeResult({
        blueprintId: blueprint.id,
        recipe: result.ok ? result.data : null,
        error: result.ok ? null : result.error,
      });
    });
    return () => {
      cancelled = true;
    };
  }, [blueprint.id]);

  const recipeCurrent =
    recipeResult?.blueprintId === blueprint.id ? recipeResult : null;
  const recipe = recipeCurrent?.recipe ?? null;
  const recipeError = recipeCurrent?.error ?? null;
  const recipeLoading = recipeCurrent === null;

  const renameValue = renameDraft ?? displayName;
  const trimmedName = renameValue.trim();
  const dirty = renameDraft !== null && trimmedName !== displayName && trimmedName.length > 0;

  async function handleRename() {
    if (!dirty || saving) return;
    setSaving(true);
    const result = await updateBlueprint(blueprint.id, { name: trimmedName });
    setSaving(false);
    if (!result.ok) {
      toast.error(result.error);
      return;
    }
    setDisplayName(result.data.name);
    setRenameDraft(null);
    toast.success("Blueprint renamed.");
    router.refresh();
  }

  async function handleSaveTemplate() {
    if (savingTemplate || templateSaved) return;
    setSavingTemplate(true);
    const result = await saveItem({
      projectId: blueprint.project_id ?? undefined,
      itemType: "edit_blueprint",
      editBlueprintId: blueprint.id,
    });
    setSavingTemplate(false);
    if (!result.ok) {
      toast.error(result.error);
      return;
    }
    setTemplateSaved(true);
    toast.success("Blueprint saved to your collection.");
  }

  function toggleSegment(index: number) {
    setExpanded((previous) => ({ ...previous, [index]: !previous[index] }));
  }

  function openSegment(index: number) {
    setSelectedIndex(index);
    setExpanded((previous) => ({ ...previous, [index]: true }));
  }

  const rolesPresent = Array.from(
    new Set(doc.segments.map((segment) => roleKey(segment.content.role))),
  );
  const audio = doc.audio_summary;
  const captions = doc.captions;
  const pacing = doc.pacing;
  const canvas = doc.canvas;

  return (
    <div className="space-y-4">
      <Card className="gap-0 border-white/[0.07] bg-card/60 p-4">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0 flex-1">
            <div className="flex items-center gap-2 text-[11px] font-semibold uppercase tracking-[0.16em] text-violet-300/90">
              <Layers className="size-3.5" /> Editing blueprint
            </div>
            <div className="mt-1.5 flex flex-wrap items-center gap-2">
              <h2 className="text-lg font-semibold tracking-tight text-zinc-50">
                {displayName}
              </h2>
              <Badge variant="secondary" className="bg-white/[0.06] text-[11px] text-zinc-300">
                v{blueprint.version}
              </Badge>
              <Badge variant="secondary" className="bg-white/[0.06] text-[11px] text-zinc-300">
                schema {blueprint.schema_version}
              </Badge>
              {blueprint.is_template && (
                <Badge className="border border-violet-400/25 bg-violet-500/15 text-[11px] text-violet-200">
                  Template
                </Badge>
              )}
            </div>
          </div>
          <div className="flex w-full items-center gap-1.5 sm:w-auto">
            <Pencil className="size-3.5 shrink-0 text-zinc-500" />
            <Input
              value={renameValue}
              onChange={(event) => setRenameDraft(event.target.value)}
              maxLength={120}
              aria-label="Blueprint name"
              className="h-8 min-w-0 flex-1 border-white/10 bg-white/[0.03] text-xs sm:w-56"
            />
            <Button
              size="sm"
              variant="secondary"
              className="h-8 shrink-0 gap-1.5"
              disabled={!dirty || saving}
              onClick={() => void handleRename()}
            >
              <Check className="size-3.5" /> Save
            </Button>
          </div>
        </div>

        <div className="mt-2.5 flex justify-end">
          <Button
            size="sm"
            variant="secondary"
            className="h-7 gap-1.5"
            disabled={savingTemplate || templateSaved}
            onClick={() => void handleSaveTemplate()}
          >
            {templateSaved ? (
              <BookmarkCheck className="size-3" />
            ) : (
              <BookmarkPlus className="size-3" />
            )}
            {templateSaved ? "Template saved" : "Save template"}
          </Button>
        </div>

        <div className="mt-3 space-y-1.5">
          <p className="text-sm font-medium text-zinc-100">{doc.summary.topic}</p>
          {doc.summary.hook && (
            <p className="text-xs leading-relaxed text-zinc-300">
              <span className="text-muted-foreground">Hook: </span>
              {doc.summary.hook}
            </p>
          )}
          {doc.summary.conclusion && (
            <p className="text-xs leading-relaxed text-zinc-300">
              <span className="text-muted-foreground">Ending: </span>
              {doc.summary.conclusion}
            </p>
          )}
          {doc.summary.structure.length > 0 && (
            <div className="flex flex-wrap items-center gap-1 pt-1">
              {doc.summary.structure.map((step, index) => (
                <span key={`${index}-${step}`} className="flex items-center gap-1">
                  {index > 0 && <span className="text-zinc-600">→</span>}
                  <Badge
                    className={cn("border text-[11px]", ROLE_BADGE[roleKey(step)])}
                  >
                    {roleLabel(step)}
                  </Badge>
                </span>
              ))}
            </div>
          )}
        </div>

        <div className="mt-4 grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
          <Metric
            label="Canvas"
            value={`${canvas.width} × ${canvas.height} · ${canvas.aspect_ratio}`}
            hint={`${Math.round(canvas.fps * 100) / 100} fps · ${formatClock(doc.duration_seconds)} long`}
          />
          <Metric
            label="Pacing"
            value={`${pacing.cuts_per_minute} cuts / min`}
            hint={`median shot ${pacing.median_cut_seconds} s · opening shot ${pacing.opening_cut_seconds} s`}
          />
          <Metric
            label="Structure"
            value={`${doc.segments.length} ${doc.segments.length === 1 ? "shot" : "shots"}`}
            hint={`${rolesPresent.length} distinct story roles`}
          />
          <Metric
            label="Captions"
            value={captions.present ? "Burned-in captions" : "No burned-in captions"}
            hint={
              captions.present
                ? `${shotLabel(captions.style.preset)} · ${captions.style.uppercase ? "uppercase" : "mixed case"}`
                : captions.summary || undefined
            }
          />
          <Metric
            label="Voice"
            value={audio.has_voiceover ? "Voiceover or speech" : "No speech detected"}
            hint={audio.background_audio_present ? "Background music or tone present" : "No steady background audio"}
          />
          <Metric
            label="Music"
            value={audio.music_bpm !== null ? `${audio.music_bpm} BPM` : "Tempo not detected"}
            hint={audio.music_style ?? "No music style detected"}
          />
        </div>

        {captions.summary && captions.present && (
          <p className="mt-3 text-xs leading-relaxed text-muted-foreground">
            <span className="text-zinc-300">Captions style: </span>
            {captions.summary}
          </p>
        )}

        <div className="mt-4">
          <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-muted-foreground">
            <span>Timeline · click a shot to open its details</span>
            <span>
              {formatClock(0)} → {formatClock(doc.duration_seconds)}
            </span>
          </div>
          <div className="mt-1.5 flex h-9 w-full gap-[2px] overflow-hidden rounded-lg border border-white/[0.06] bg-white/[0.03] p-1">
            {doc.segments.map((segment) => (
              <button
                key={segment.index}
                type="button"
                onClick={() => openSegment(segment.index)}
                aria-label={`Shot ${segment.index + 1}: ${roleLabel(segment.content.role)}`}
                title={`Shot ${segment.index + 1} · ${formatClock(segment.start_seconds)} – ${formatClock(segment.end_seconds)} · ${roleLabel(segment.content.role)} · ${shotLabel(segment.shot_type)}`}
                style={{
                  width: `${Math.max(1, (segment.duration_seconds / doc.duration_seconds) * 100)}%`,
                }}
                className={cn(
                  "h-full min-w-[6px] shrink cursor-pointer rounded-[4px] border border-black/20 transition",
                  ROLE_BAR[roleKey(segment.content.role)],
                  selectedIndex === segment.index
                    ? "ring-2 ring-violet-300/80"
                    : "hover:brightness-125",
                )}
              />
            ))}
          </div>
          <div className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-muted-foreground">
            {rolesPresent.map((role) => (
              <span key={role} className="inline-flex items-center gap-1.5">
                <span className={cn("size-2 rounded-full", ROLE_DOT[role])} />
                {roleLabel(role)}
              </span>
            ))}
          </div>
        </div>
      </Card>

      <Card className="gap-0 border-white/[0.07] bg-card/60 p-4">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0">
            <div className="flex items-center gap-2 text-[11px] font-semibold uppercase tracking-[0.16em] text-violet-300/90">
              <Sparkles className="size-3.5" /> Named style recipe
            </div>
            <p className="mt-1.5 text-xs leading-relaxed text-muted-foreground">
              Pick the closest named style from the measured blueprint, then
              render it on your own footage with the style menu.
            </p>
          </div>
          {recipe && (
            <Badge
              variant="secondary"
              className="bg-white/[0.06] text-[11px] text-zinc-300"
            >
              {Math.round(recipe.confidence * 100)}% match
            </Badge>
          )}
        </div>

        {recipeLoading ? (
          <div className="mt-3 flex items-center gap-2 text-xs text-muted-foreground">
            <Loader2 className="size-3.5 animate-spin" /> Reading the measured
            style…
          </div>
        ) : recipeError ? (
          <p className="mt-3 text-xs leading-relaxed text-red-200/80">
            {recipeError}
          </p>
        ) : recipe ? (
          <div className="mt-3 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-white/[0.07] bg-white/[0.02] p-3">
              <div className="min-w-0">
                <p className="text-sm font-medium text-zinc-100">
                  {recipe.style_name}
                </p>
                <p className="mt-0.5 text-[11px] text-muted-foreground">
                  {recipe.family === "talking_head"
                    ? "Talking head"
                    : "Music + beat"}{" "}
                  · {recipe.engine === "python" ? "Python renderer" : "HyperFrames"}
                </p>
              </div>
              <Button
                size="sm"
                className="h-8 shrink-0 gap-1.5"
                onClick={() =>
                  router.push(`/content?style=${encodeURIComponent(recipe.style_id)}`)
                }
              >
                Open in style menu
                <ArrowRight className="size-3.5" />
              </Button>
            </div>

            {recipe.reasons.length > 0 && (
              <ul className="space-y-1 text-xs leading-relaxed text-zinc-300">
                {recipe.reasons.map((reason, index) => (
                  <li key={`${index}-${reason}`} className="flex gap-2">
                    <span className="text-violet-300">·</span>
                    <span>{reason}</span>
                  </li>
                ))}
              </ul>
            )}

            <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
              <Metric
                label="Cut rhythm"
                value={`${recipe.params.cut_every_seconds} s`}
                hint={`${recipe.params.cuts_per_minute} cuts / min measured`}
              />
              <Metric
                label="Zoom"
                value={
                  recipe.params.zoom_punch > 0
                    ? `+${Math.round(recipe.params.zoom_punch * 100)}%`
                    : "None measured"
                }
                hint={`Opening shot ${recipe.params.opening_shot_seconds} s`}
              />
              <Metric
                label="Captions"
                value={recipe.params.captions.present ? "Burned-in captions" : "No captions"}
                hint={
                  recipe.params.captions.preset
                    ? `${recipe.params.captions.preset}${recipe.params.captions.uppercase ? " · uppercase" : ""}`
                    : "No caption preset measured"
                }
              />
              <Metric
                label="Music"
                value={
                  recipe.params.music.bpm !== null
                    ? `${recipe.params.music.bpm} BPM`
                    : recipe.params.music.present
                      ? "Music present"
                      : "No music"
                }
                hint={recipe.params.music.style ?? "No music style measured"}
              />
            </div>

            {recipe.alternates.length > 0 && (
              <p className="text-[11px] text-muted-foreground">
                Also close:{" "}
                {recipe.alternates
                  .map((alternate) => alternate.style_name)
                  .join(", ")}
              </p>
            )}
          </div>
        ) : null}
      </Card>

      <div className="flex flex-wrap items-center justify-between gap-2 px-1">
        <h3 className="text-xs font-medium uppercase tracking-wider text-muted-foreground">
          Shots · {doc.segments.length}
        </h3>
        <div className="flex items-center gap-1.5">
          <button
            type="button"
            className="cursor-pointer text-[11px] text-muted-foreground underline-offset-2 hover:text-zinc-300 hover:underline"
            onClick={() =>
              setExpanded(
                Object.fromEntries(doc.segments.map((segment) => [segment.index, true])),
              )
            }
          >
            Expand all
          </button>
          <span className="text-zinc-700">·</span>
          <button
            type="button"
            className="cursor-pointer text-[11px] text-muted-foreground underline-offset-2 hover:text-zinc-300 hover:underline"
            onClick={() => setExpanded({})}
          >
            Collapse all
          </button>
        </div>
      </div>

      <div className="space-y-2.5">
        {doc.segments.map((segment) => {
          const open = Boolean(expanded[segment.index]);
          const role = roleKey(segment.content.role);
          return (
            <Card
              key={segment.index}
              className={cn(
                "gap-0 overflow-hidden border p-0 transition-colors",
                open || selectedIndex === segment.index
                  ? "border-violet-400/25 bg-card/70"
                  : "border-white/[0.07] bg-card/50",
              )}
            >
              <button
                type="button"
                onClick={() => toggleSegment(segment.index)}
                aria-expanded={open}
                className="flex w-full cursor-pointer items-start gap-3 p-3 text-left"
              >
                <span className="mt-px grid size-6 shrink-0 place-items-center rounded-md bg-white/[0.06] text-[11px] font-medium text-zinc-300">
                  {segment.index + 1}
                </span>
                <span className="min-w-0 flex-1">
                  <span className="flex flex-wrap items-center gap-1.5">
                    <Badge className={cn("border", ROLE_BADGE[role])}>
                      {roleLabel(segment.content.role)}
                    </Badge>
                    <span className="inline-flex items-center gap-1 rounded bg-white/[0.04] px-1.5 py-0.5 text-[11px] text-zinc-300">
                      <Clock className="size-3" />
                      {formatClock(segment.start_seconds)} – {formatClock(segment.end_seconds)}
                    </span>
                    <span className="rounded bg-white/[0.04] px-1.5 py-0.5 text-[11px] text-zinc-400">
                      {segment.duration_seconds.toFixed(1)} s
                    </span>
                    <span className="text-[11px] capitalize text-zinc-400">
                      {shotLabel(segment.shot_type)}
                    </span>
                    {segment.on_screen_text.length > 0 && (
                      <span className="inline-flex items-center gap-1 rounded bg-amber-500/10 px-1.5 py-0.5 text-[11px] text-amber-200">
                        <Type className="size-3" />
                        {segment.on_screen_text.length} text
                      </span>
                    )}
                    {segment.content.transcript && (
                      <span className="inline-flex items-center gap-1 rounded bg-white/[0.04] px-1.5 py-0.5 text-[11px] text-zinc-400">
                        <MessageSquareText className="size-3" />
                        speech
                      </span>
                    )}
                  </span>
                  <span className="mt-1 block truncate text-xs text-zinc-400">
                    {segment.replacement_requirement.semantic_query}
                  </span>
                </span>
                {open ? (
                  <ChevronDown className="mt-0.5 size-4 shrink-0 text-zinc-500" />
                ) : (
                  <ChevronRight className="mt-0.5 size-4 shrink-0 text-zinc-500" />
                )}
              </button>
              {open && <SegmentDetails segment={segment} />}
            </Card>
          );
        })}
      </div>
    </div>
  );
}
