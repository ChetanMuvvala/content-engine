"use client";

import { useState } from "react";
import Link from "next/link";
import { toast } from "sonner";
import {
  BarChart3,
  CalendarClock,
  CircleAlert,
  ExternalLink,
  Eye,
  Heart,
  Link2,
  Loader2,
  MessageCircle,
  Play,
  Plus,
  RefreshCw,
  Send,
  Sparkles,
  TrendingUp,
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import {
  addManualSnapshot,
  cancelPublication,
  connectYouTube,
  disconnectYouTube,
  getInsightsState,
  ignoreComment,
  replyToComment,
  schedulePublication,
  syncComments,
  syncPerformance,
} from "@/lib/actions/insights";
import type {
  Comment,
  ContentItem,
  InsightsResponse,
  IntegrationOut,
  PostPrivacy,
  Publication,
} from "@/lib/api/types";
import { cn } from "@/lib/utils";

interface InsightsViewProps {
  projectId: string | null;
  projectName: string | null;
  contentItems: ContentItem[];
  initialInsights: InsightsResponse | null;
  initialPublications: Publication[];
  initialComments: Comment[];
  initialYouTube: IntegrationOut | null;
  publishConfigured: boolean;
  apiKeyConfigured: boolean;
  connectionResult: string | null;
  initialError: string | null;
}

type PlatformValue = "youtube" | "instagram" | "tiktok" | "other";

const PLATFORM_LABELS: Record<string, string> = {
  youtube: "YouTube",
  instagram: "Instagram",
  tiktok: "TikTok",
  other: "Other",
};

const PLATFORM_CLASSES: Record<string, string> = {
  youtube: "border-red-400/25 bg-red-500/10 text-red-200",
  instagram: "border-pink-400/25 bg-pink-500/10 text-pink-200",
  tiktok: "border-cyan-400/25 bg-cyan-500/10 text-cyan-200",
  other: "border-white/10 bg-white/[0.04] text-zinc-300",
};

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

function formatDateTime(value: string | null | undefined): string {
  if (!value) return "—";
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return "—";
  return parsed.toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function parseMetric(value: string): { value: number | null; valid: boolean } {
  const trimmed = value.trim();
  if (!trimmed) return { value: null, valid: true };
  const parsed = Number(trimmed);
  if (!Number.isFinite(parsed) || parsed < 0) return { value: null, valid: false };
  return { value: Math.floor(parsed), valid: true };
}

function PlatformBadge({ platform }: { platform: string }) {
  return (
    <Badge
      variant="outline"
      className={cn(
        "shrink-0 text-[10px] uppercase tracking-wide",
        PLATFORM_CLASSES[platform] ?? PLATFORM_CLASSES.other,
      )}
    >
      {PLATFORM_LABELS[platform] ?? platform}
    </Badge>
  );
}

function StatusBadge({ status }: { status: Publication["status"] | Comment["status"] }) {
  const styles: Record<string, string> = {
    scheduled: "border-sky-400/25 bg-sky-500/10 text-sky-200",
    publishing: "border-violet-400/25 bg-violet-500/10 text-violet-200",
    published: "border-emerald-400/25 bg-emerald-500/10 text-emerald-200",
    failed: "border-red-400/25 bg-red-500/10 text-red-200",
    canceled: "border-white/10 bg-white/[0.04] text-zinc-400",
    new: "border-amber-400/25 bg-amber-500/10 text-amber-200",
    replied: "border-emerald-400/25 bg-emerald-500/10 text-emerald-200",
    ignored: "border-white/10 bg-white/[0.04] text-zinc-400",
  };
  return (
    <Badge
      variant="outline"
      className={cn("capitalize", styles[status] ?? styles.canceled)}
    >
      {status}
    </Badge>
  );
}

function SectionCard({
  title,
  description,
  action,
  children,
  className,
}: {
  title: string;
  description?: string;
  action?: React.ReactNode;
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <Card className={cn("gap-0 border-0 bg-card py-0 ring-1 ring-white/[0.07]", className)}>
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-white/[0.06] px-5 py-4">
        <div className="min-w-0">
          <h2 className="text-[15px] font-medium text-zinc-100">{title}</h2>
          {description && (
            <p className="mt-0.5 text-xs leading-relaxed text-muted-foreground">
              {description}
            </p>
          )}
        </div>
        {action ? <div className="shrink-0">{action}</div> : null}
      </div>
      <div className="px-5 py-4">{children}</div>
    </Card>
  );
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
    <label className="block min-w-0 space-y-1">
      <span className="block text-[11px] font-medium uppercase tracking-[0.12em] text-zinc-500">
        {label}
      </span>
      {children}
      {hint && <span className="block text-[10px] text-muted-foreground">{hint}</span>}
    </label>
  );
}

const selectClass =
  "h-9 w-full rounded-md border border-white/[0.08] bg-black/25 px-3 text-sm text-zinc-100 outline-none transition-colors focus:border-violet-400/40 disabled:cursor-not-allowed disabled:opacity-50";

export function InsightsView({
  projectId,
  projectName,
  contentItems,
  initialInsights,
  initialPublications,
  initialComments,
  initialYouTube,
  publishConfigured,
  apiKeyConfigured,
  connectionResult,
  initialError,
}: InsightsViewProps) {
  const [insights, setInsights] = useState<InsightsResponse | null>(initialInsights);
  const [publications, setPublications] = useState<Publication[]>(initialPublications);
  const [comments, setComments] = useState<Comment[]>(initialComments);
  const [youtube, setYoutube] = useState<IntegrationOut | null>(initialYouTube);
  const [loadError, setLoadError] = useState<string | null>(initialError);
  const [busy, setBusy] = useState<string | null>(null);
  const [replyDrafts, setReplyDrafts] = useState<Record<string, string>>({});

  const defaultContentId = contentItems[0]?.id ?? "";
  const [publishContentId, setPublishContentId] = useState(defaultContentId);
  const [publishTitle, setPublishTitle] = useState(contentItems[0]?.title ?? "");
  const [publishDescription, setPublishDescription] = useState("");
  const [publishPrivacy, setPublishPrivacy] = useState<PostPrivacy>("private");
  const [publishWhen, setPublishWhen] = useState("");

  const [snapshotContentId, setSnapshotContentId] = useState(defaultContentId);
  const [snapshotPlatform, setSnapshotPlatform] = useState<PlatformValue>("instagram");
  const [snapshotUrl, setSnapshotUrl] = useState("");
  const [snapshotMetrics, setSnapshotMetrics] = useState({
    views: "",
    likes: "",
    comments: "",
    shares: "",
    saves: "",
  });

  const connected = youtube !== null;
  const canPublish = connected && publishConfigured && contentItems.length > 0;
  const stats = insights?.summary;

  async function refresh(showToast = false): Promise<void> {
    const result = await getInsightsState(projectId);
    if (result.ok) {
      setInsights(result.data.insights);
      setPublications(result.data.publications);
      setComments(result.data.comments);
      setLoadError(null);
      if (showToast) toast.success("Insights refreshed.");
    } else {
      toast.error(result.error);
    }
  }

  function refreshSoon(): void {
    window.setTimeout(() => {
      void refresh();
    }, 2500);
  }

  async function handleRefresh(): Promise<void> {
    setBusy("refresh");
    await refresh(true);
    setBusy(null);
  }

  async function handleConnect(): Promise<void> {
    setBusy("connect");
    const result = await connectYouTube();
    if (result.ok) {
      window.location.assign(result.data.authorize_url);
      return;
    }
    toast.error(result.error);
    setBusy(null);
  }

  async function handleDisconnect(): Promise<void> {
    setBusy("disconnect");
    const result = await disconnectYouTube();
    if (result.ok) {
      setYoutube(null);
      toast.success(result.data.message);
    } else {
      toast.error(result.error);
    }
    setBusy(null);
  }

  async function handleSyncPerformance(): Promise<void> {
    setBusy("sync-performance");
    const result = await syncPerformance();
    if (result.ok) {
      toast.success(
        `Performance sync queued for ${result.data.publications} published post${
          result.data.publications === 1 ? "" : "s"
        }. Refreshing in a few seconds.`,
      );
      refreshSoon();
    } else {
      toast.error(result.error);
    }
    setBusy(null);
  }

  async function handleSyncComments(): Promise<void> {
    setBusy("sync-comments");
    const result = await syncComments();
    if (result.ok) {
      toast.success(
        `Comment sync queued for ${result.data.publications} published post${
          result.data.publications === 1 ? "" : "s"
        }. Refreshing in a few seconds.`,
      );
      refreshSoon();
    } else {
      toast.error(result.error);
    }
    setBusy(null);
  }

  async function handleManualSnapshot(event: React.FormEvent): Promise<void> {
    event.preventDefault();
    if (!snapshotContentId) {
      toast.error("Create a content item first.");
      return;
    }
    const parsed = {
      views: parseMetric(snapshotMetrics.views),
      likes: parseMetric(snapshotMetrics.likes),
      comments: parseMetric(snapshotMetrics.comments),
      shares: parseMetric(snapshotMetrics.shares),
      saves: parseMetric(snapshotMetrics.saves),
    };
    if (Object.values(parsed).some((metric) => !metric.valid)) {
      toast.error("Enter whole numbers of 0 or more for the metrics.");
      return;
    }
    if (Object.values(parsed).every((metric) => metric.value === null)) {
      toast.error("Enter at least one metric.");
      return;
    }
    setBusy("snapshot");
    const result = await addManualSnapshot({
      contentItemId: snapshotContentId,
      platform: snapshotPlatform,
      url: snapshotUrl.trim() || undefined,
      views: parsed.views.value,
      likes: parsed.likes.value,
      comments: parsed.comments.value,
      shares: parsed.shares.value,
      saves: parsed.saves.value,
    });
    if (result.ok) {
      toast.success("Performance snapshot saved.");
      setSnapshotUrl("");
      setSnapshotMetrics({ views: "", likes: "", comments: "", shares: "", saves: "" });
      await refresh();
    } else {
      toast.error(result.error);
    }
    setBusy(null);
  }

  async function handleSchedule(event: React.FormEvent): Promise<void> {
    event.preventDefault();
    if (!publishContentId) {
      toast.error("Select a content item with a rendered video.");
      return;
    }
    if (!youtube) {
      toast.error("Connect YouTube first.");
      return;
    }
    let scheduledFor: string | undefined;
    if (publishWhen) {
      const date = new Date(publishWhen);
      if (Number.isNaN(date.getTime())) {
        toast.error("Enter a valid publish time.");
        return;
      }
      scheduledFor = date.toISOString();
    }
    setBusy("schedule");
    const result = await schedulePublication({
      contentItemId: publishContentId,
      title: publishTitle,
      description: publishDescription,
      privacy: publishPrivacy,
      scheduledFor,
    });
    if (result.ok) {
      toast.success(
        scheduledFor
          ? "Post scheduled. The worker uploads it at the scheduled time."
          : "Publish queued. The worker uploads it in a few seconds.",
      );
      setPublishWhen("");
      await refresh();
      refreshSoon();
    } else {
      toast.error(result.error);
    }
    setBusy(null);
  }

  async function handleCancel(publicationId: string): Promise<void> {
    setBusy(`cancel:${publicationId}`);
    const result = await cancelPublication(publicationId);
    if (result.ok) {
      toast.success("Scheduled post canceled.");
      await refresh();
    } else {
      toast.error(result.error);
    }
    setBusy(null);
  }

  async function handleReply(commentId: string): Promise<void> {
    const draft = replyDrafts[commentId] ?? "";
    if (!draft.trim()) {
      toast.error("Write a reply first.");
      return;
    }
    setBusy(`reply:${commentId}`);
    const result = await replyToComment(commentId, draft);
    if (result.ok) {
      setComments((current) =>
        current.map((comment) => (comment.id === commentId ? result.data : comment)),
      );
      setReplyDrafts((current) => ({ ...current, [commentId]: "" }));
      toast.success("Reply posted on YouTube.");
    } else {
      toast.error(result.error);
    }
    setBusy(null);
  }

  async function handleIgnore(commentId: string): Promise<void> {
    setBusy(`ignore:${commentId}`);
    const result = await ignoreComment(commentId);
    if (result.ok) {
      setComments((current) =>
        current.map((comment) => (comment.id === commentId ? result.data : comment)),
      );
      toast.success("Comment marked as ignored.");
    } else {
      toast.error(result.error);
    }
    setBusy(null);
  }

  function onPublishContentChange(value: string): void {
    setPublishContentId(value);
    const item = contentItems.find((content) => content.id === value);
    if (item) setPublishTitle(item.title);
  }

  return (
    <div className="space-y-5">
      {connectionResult === "error" && (
        <div className="flex items-start gap-2.5 rounded-xl border border-red-400/20 bg-red-500/10 px-4 py-3 text-sm text-red-200">
          <CircleAlert className="mt-0.5 size-4 shrink-0" />
          YouTube connection failed. Try again.
        </div>
      )}
      {connectionResult === "connected" && !connected && (
        <div className="flex items-start gap-2.5 rounded-xl border border-emerald-400/20 bg-emerald-500/10 px-4 py-3 text-sm text-emerald-200">
          <Sparkles className="mt-0.5 size-4 shrink-0" />
          YouTube connected. Refresh the page if the status does not update.
        </div>
      )}
      {loadError && (
        <div className="flex items-start gap-2.5 rounded-xl border border-red-400/20 bg-red-500/10 px-4 py-3 text-sm text-red-200">
          <CircleAlert className="mt-0.5 size-4 shrink-0" />
          {loadError}
        </div>
      )}

      <Card className="gap-0 border-0 bg-card py-0 ring-1 ring-white/[0.07]">
        <div className="flex flex-wrap items-center justify-between gap-3 px-5 py-4">
          <div className="flex min-w-0 items-center gap-3">
            <div className="grid size-9 shrink-0 place-items-center rounded-lg border border-red-400/20 bg-red-500/10 text-red-200">
              <Play className="size-4" />
            </div>
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <p className="text-sm font-medium text-zinc-100">YouTube publishing</p>
                {connected ? (
                  <Badge
                    variant="outline"
                    className="border-emerald-400/25 bg-emerald-500/10 text-emerald-200"
                  >
                    Connected
                  </Badge>
                ) : (
                  <Badge variant="outline" className="border-white/10 bg-white/[0.04] text-zinc-400">
                    Not connected
                  </Badge>
                )}
              </div>
              <p className="mt-0.5 text-xs leading-relaxed text-muted-foreground">
                {connected
                  ? `Uploads go to ${youtube?.account_label ?? "your YouTube channel"}.`
                  : publishConfigured
                    ? "Connect a YouTube account to publish renders, sync performance and reply to comments."
                    : "Set GOOGLE_OAUTH_CLIENT_ID, GOOGLE_OAUTH_CLIENT_SECRET and INTEGRATION_ENCRYPTION_KEY on the backend to turn on YouTube publishing."}
              </p>
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {connected ? (
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={handleDisconnect}
                disabled={busy !== null}
                className="border-white/10 bg-white/[0.03]"
              >
                {busy === "disconnect" ? <Loader2 className="size-3.5 animate-spin" /> : null}
                Disconnect
              </Button>
            ) : (
              <Button
                type="button"
                size="sm"
                onClick={handleConnect}
                disabled={busy !== null || !publishConfigured}
                className="bg-zinc-50 text-zinc-950 hover:bg-zinc-200"
              >
                {busy === "connect" ? (
                  <Loader2 className="size-3.5 animate-spin" />
                ) : (
                  <Play className="size-3.5" />
                )}
                Connect YouTube
              </Button>
            )}
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={handleRefresh}
              disabled={busy !== null}
              className="border-white/10 bg-white/[0.03]"
            >
              {busy === "refresh" ? (
                <Loader2 className="size-3.5 animate-spin" />
              ) : (
                <RefreshCw className="size-3.5" />
              )}
              Refresh
            </Button>
          </div>
        </div>
      </Card>

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        {[
          {
            label: "Published posts",
            value: formatCount(stats?.published_posts ?? 0),
            icon: Send,
            hint: `${formatCount(stats?.tracked_posts ?? 0)} content item${
              (stats?.tracked_posts ?? 0) === 1 ? "" : "s"
            } with metrics`,
          },
          {
            label: "Total views",
            value: formatCount(stats?.total_views ?? 0),
            icon: Eye,
            hint: `${formatCount(stats?.total_likes ?? 0)} likes · ${formatCount(
              stats?.total_comments ?? 0,
            )} comments`,
          },
          {
            label: "Engagement rate",
            value: formatPercent(stats?.engagement_rate),
            icon: TrendingUp,
            hint: "Likes, comments, shares and saves ÷ views",
          },
          {
            label: "Snapshots",
            value: formatCount(stats?.snapshots ?? 0),
            icon: BarChart3,
            hint: `${formatCount(stats?.total_saves ?? 0)} saves · ${formatCount(
              stats?.total_shares ?? 0,
            )} shares`,
          },
        ].map((item) => (
          <Card
            key={item.label}
            className="gap-0 border-0 bg-card px-4 py-4 ring-1 ring-white/[0.07]"
          >
            <div className="flex items-center justify-between gap-2">
              <span className="text-[11px] font-medium uppercase tracking-[0.12em] text-zinc-500">
                {item.label}
              </span>
              <item.icon className="size-4 text-violet-300/80" />
            </div>
            <p className="mt-2 text-2xl font-semibold tracking-tight text-zinc-50">
              {item.value}
            </p>
            <p className="mt-1 text-[11px] leading-relaxed text-muted-foreground">{item.hint}</p>
          </Card>
        ))}
      </div>

      <div className="grid gap-5 lg:grid-cols-2">
        <SectionCard
          title="Performance by platform"
          description="Latest snapshot per content item and platform."
        >
          {insights && insights.platforms.length > 0 ? (
            <ul className="space-y-2.5">
              {insights.platforms.map((platform) => (
                <li
                  key={platform.platform}
                  className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-white/[0.06] bg-black/15 px-3 py-2.5"
                >
                  <div className="flex min-w-0 items-center gap-2.5">
                    <PlatformBadge platform={platform.platform} />
                    <span className="text-xs text-muted-foreground">
                      {platform.posts} post{platform.posts === 1 ? "" : "s"}
                    </span>
                  </div>
                  <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-zinc-300">
                    <span className="inline-flex items-center gap-1">
                      <Eye className="size-3.5 text-zinc-500" />
                      {formatCount(platform.views)}
                    </span>
                    <span className="inline-flex items-center gap-1">
                      <Heart className="size-3.5 text-zinc-500" />
                      {formatCount(platform.likes)}
                    </span>
                    <span className="inline-flex items-center gap-1">
                      <MessageCircle className="size-3.5 text-zinc-500" />
                      {formatCount(platform.comments)}
                    </span>
                    <span className="font-medium text-zinc-100">
                      {formatPercent(platform.engagement_rate)}
                    </span>
                  </div>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-sm leading-relaxed text-muted-foreground">
              No performance data yet. Publish a video and sync performance, or add a manual
              snapshot below.
            </p>
          )}
        </SectionCard>

        <SectionCard
          title="Top content"
          description="Ranked by views from the latest snapshot."
        >
          {insights && insights.top_content.length > 0 ? (
            <ul className="space-y-2.5">
              {insights.top_content.slice(0, 5).map((item, index) => (
                <li
                  key={`${item.content_item_id}-${item.platform}`}
                  className="rounded-lg border border-white/[0.06] bg-black/15 px-3 py-2.5"
                >
                  <div className="flex items-start justify-between gap-3">
                    <div className="flex min-w-0 items-start gap-2.5">
                      <span className="mt-0.5 grid size-5 shrink-0 place-items-center rounded-md bg-violet-500/15 text-[10px] font-semibold text-violet-200">
                        {index + 1}
                      </span>
                      <div className="min-w-0">
                        <p className="truncate text-sm font-medium text-zinc-100">{item.title}</p>
                        <div className="mt-1 flex flex-wrap items-center gap-2 text-[11px] text-muted-foreground">
                          <PlatformBadge platform={item.platform} />
                          {item.template_name && <span>{item.template_name}</span>}
                        </div>
                      </div>
                    </div>
                    <div className="shrink-0 text-right">
                      <p className="text-sm font-semibold text-zinc-50">{formatCount(item.views)}</p>
                      <p className="text-[11px] text-muted-foreground">views</p>
                    </div>
                  </div>
                  <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-[11px] text-muted-foreground">
                    <span className="inline-flex items-center gap-1">
                      <Heart className="size-3" /> {formatCount(item.likes)}
                    </span>
                    <span className="inline-flex items-center gap-1">
                      <MessageCircle className="size-3" /> {formatCount(item.comments)}
                    </span>
                    <span>Engagement {formatPercent(item.engagement_rate)}</span>
                    {item.url && (
                      <a
                        href={item.url}
                        target="_blank"
                        rel="noreferrer"
                        className="inline-flex items-center gap-1 text-violet-200 hover:text-violet-100"
                      >
                        <ExternalLink className="size-3" /> Open post
                      </a>
                    )}
                  </div>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-sm leading-relaxed text-muted-foreground">
              No tracked posts yet.
            </p>
          )}
        </SectionCard>
      </div>

      <div className="grid gap-5 lg:grid-cols-2">
        <SectionCard title="Top editing templates" description="Grouped by reference blueprint.">
          {insights && insights.top_templates.length > 0 ? (
            <ul className="space-y-2">
              {insights.top_templates.map((template) => (
                <li
                  key={template.blueprint_id ?? template.name}
                  className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-white/[0.06] bg-black/15 px-3 py-2.5"
                >
                  <div className="min-w-0">
                    <p className="truncate text-sm text-zinc-100">{template.name}</p>
                    <p className="text-[11px] text-muted-foreground">
                      {template.posts} tracked post{template.posts === 1 ? "" : "s"}
                    </p>
                  </div>
                  <div className="text-right">
                    <p className="text-sm font-medium text-zinc-50">{formatCount(template.views)}</p>
                    <p className="text-[11px] text-muted-foreground">
                      {formatPercent(template.engagement_rate)} engagement
                    </p>
                  </div>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-sm leading-relaxed text-muted-foreground">
              Templates appear after content with a reference blueprint gets performance data.
            </p>
          )}
        </SectionCard>

        <SectionCard
          title="Successful hooks"
          description="First caption text of your best-performing posts."
        >
          {insights && insights.top_hooks.length > 0 ? (
            <ul className="space-y-2">
              {insights.top_hooks.map((hook, index) => (
                <li
                  key={`${hook.content_item_id}-${hook.platform}-${index}`}
                  className="rounded-lg border border-white/[0.06] bg-black/15 px-3 py-2.5"
                >
                  <div className="flex items-start justify-between gap-3">
                    <div className="flex min-w-0 items-start gap-2">
                      <span className="mt-0.5 text-violet-300">
                        <Sparkles className="size-3.5" />
                      </span>
                      <div className="min-w-0">
                        <p className="text-sm leading-snug text-zinc-100">{hook.hook}</p>
                        <p className="mt-0.5 truncate text-[11px] text-muted-foreground">
                          {hook.title} · {hook.platform}
                        </p>
                      </div>
                    </div>
                    <div className="shrink-0 text-right">
                      <p className="text-sm font-medium text-zinc-50">{formatCount(hook.views)}</p>
                      <p className="text-[11px] text-muted-foreground">
                        {formatPercent(hook.engagement_rate)}
                      </p>
                    </div>
                  </div>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-sm leading-relaxed text-muted-foreground">
              Hooks come from the first caption segment of tracked content items.
            </p>
          )}
        </SectionCard>
      </div>

      <div className="grid gap-5 lg:grid-cols-2">
        <SectionCard
          title="Publish to YouTube"
          description="Upload the latest final render of a content item. New uploads start as private by default until you review them."
        >
          {contentItems.length === 0 ? (
            <div className="space-y-3">
              <p className="text-sm leading-relaxed text-muted-foreground">
                No content items in {projectName ?? "your projects"} yet. Create and render a
                content item in the Production Studio first.
              </p>
              <Button asChild variant="outline" size="sm" className="border-white/10 bg-white/[0.03]">
                <Link href="/content">Go to Content</Link>
              </Button>
            </div>
          ) : (
            <form onSubmit={handleSchedule} className="space-y-3">
              <Field label="Content item">
                <select
                  className={selectClass}
                  value={publishContentId}
                  onChange={(event) => onPublishContentChange(event.target.value)}
                >
                  {contentItems.map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.title}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label="YouTube title" hint="Up to 100 characters.">
                <Input
                  value={publishTitle}
                  onChange={(event) => setPublishTitle(event.target.value)}
                  maxLength={100}
                  placeholder="Title for the upload"
                  className="border-white/[0.08] bg-black/25"
                />
              </Field>
              <Field label="Description">
                <Textarea
                  value={publishDescription}
                  onChange={(event) => setPublishDescription(event.target.value)}
                  maxLength={5000}
                  rows={2}
                  placeholder="Optional description"
                  className="border-white/[0.08] bg-black/25"
                />
              </Field>
              <div className="grid gap-3 sm:grid-cols-2">
                <Field label="Privacy">
                  <select
                    className={selectClass}
                    value={publishPrivacy}
                    onChange={(event) => setPublishPrivacy(event.target.value as PostPrivacy)}
                  >
                    <option value="private">Private</option>
                    <option value="unlisted">Unlisted</option>
                    <option value="public">Public</option>
                  </select>
                </Field>
                <Field label="Schedule for" hint="Leave empty to publish now.">
                  <Input
                    type="datetime-local"
                    value={publishWhen}
                    onChange={(event) => setPublishWhen(event.target.value)}
                    className="border-white/[0.08] bg-black/25"
                  />
                </Field>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <Button
                  type="submit"
                  size="sm"
                  disabled={busy !== null || !canPublish || !publishTitle.trim()}
                  className="bg-zinc-50 text-zinc-950 hover:bg-zinc-200"
                >
                  {busy === "schedule" ? (
                    <Loader2 className="size-3.5 animate-spin" />
                  ) : (
                    <CalendarClock className="size-3.5" />
                  )}
                  {publishWhen ? "Schedule post" : "Publish now"}
                </Button>
                {!connected && (
                  <span className="text-xs text-muted-foreground">Connect YouTube first.</span>
                )}
                {connected && publishConfigured && (
                  <span className="text-xs text-muted-foreground">
                    The worker uploads the newest final render.
                  </span>
                )}
              </div>
            </form>
          )}
        </SectionCard>

        <SectionCard
          title="Manual performance tracking"
          description="Record metrics for posts on any platform. The newest snapshot for a content item and platform is used in insights."
        >
          {contentItems.length === 0 ? (
            <p className="text-sm leading-relaxed text-muted-foreground">
              Create a content item first, then record its metrics here.
            </p>
          ) : (
            <form onSubmit={handleManualSnapshot} className="space-y-3">
              <div className="grid gap-3 sm:grid-cols-2">
                <Field label="Content item">
                  <select
                    className={selectClass}
                    value={snapshotContentId}
                    onChange={(event) => setSnapshotContentId(event.target.value)}
                  >
                    {contentItems.map((item) => (
                      <option key={item.id} value={item.id}>
                        {item.title}
                      </option>
                    ))}
                  </select>
                </Field>
                <Field label="Platform">
                  <select
                    className={selectClass}
                    value={snapshotPlatform}
                    onChange={(event) =>
                      setSnapshotPlatform(event.target.value as PlatformValue)
                    }
                  >
                    <option value="youtube">YouTube</option>
                    <option value="instagram">Instagram</option>
                    <option value="tiktok">TikTok</option>
                    <option value="other">Other</option>
                  </select>
                </Field>
              </div>
              <Field label="Post link" hint="Optional. Use a full https link.">
                <Input
                  value={snapshotUrl}
                  onChange={(event) => setSnapshotUrl(event.target.value)}
                  placeholder="https://..."
                  className="border-white/[0.08] bg-black/25"
                />
              </Field>
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-5">
                {(
                  [
                    ["views", "Views"],
                    ["likes", "Likes"],
                    ["comments", "Comments"],
                    ["shares", "Shares"],
                    ["saves", "Saves"],
                  ] as const
                ).map(([key, label]) => (
                  <Field key={key} label={label}>
                    <Input
                      type="number"
                      min={0}
                      step={1}
                      inputMode="numeric"
                      value={snapshotMetrics[key]}
                      onChange={(event) =>
                        setSnapshotMetrics((current) => ({
                          ...current,
                          [key]: event.target.value,
                        }))
                      }
                      placeholder="0"
                      className="border-white/[0.08] bg-black/25"
                    />
                  </Field>
                ))}
              </div>
              <Button
                type="submit"
                size="sm"
                disabled={busy !== null}
                className="bg-zinc-50 text-zinc-950 hover:bg-zinc-200"
              >
                {busy === "snapshot" ? (
                  <Loader2 className="size-3.5 animate-spin" />
                ) : (
                  <Plus className="size-3.5" />
                )}
                Save snapshot
              </Button>
            </form>
          )}
        </SectionCard>
      </div>

      <SectionCard
        title="Publishing queue"
        description="Scheduled, published and failed uploads."
        action={
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={handleSyncPerformance}
            disabled={busy !== null || !connected}
            className="border-white/10 bg-white/[0.03]"
          >
            {busy === "sync-performance" ? (
              <Loader2 className="size-3.5 animate-spin" />
            ) : (
              <RefreshCw className="size-3.5" />
            )}
            Sync performance
          </Button>
        }
      >
        {publications.length === 0 ? (
          <p className="text-sm leading-relaxed text-muted-foreground">
            No posts yet. Schedule a rendered content item above.
          </p>
        ) : (
          <ul className="space-y-2.5">
            {publications.map((publication) => (
              <li
                key={publication.id}
                className="rounded-lg border border-white/[0.06] bg-black/15 px-3 py-3"
              >
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <PlatformBadge platform={publication.platform} />
                      <StatusBadge status={publication.status} />
                      <span className="text-xs text-muted-foreground">
                        {publication.content_title ?? "Content item"}
                      </span>
                    </div>
                    <p className="mt-1.5 truncate text-sm font-medium text-zinc-100">
                      {publication.title}
                    </p>
                    <p className="mt-0.5 text-[11px] text-muted-foreground">
                      {publication.status === "published"
                        ? `Published ${formatDateTime(publication.published_at)} · ${publication.privacy}`
                        : `Scheduled ${formatDateTime(publication.scheduled_for)} · ${publication.privacy}`}
                    </p>
                    {publication.error && (
                      <p className="mt-1 text-xs leading-relaxed text-red-300">
                        {publication.error}
                      </p>
                    )}
                  </div>
                  <div className="flex shrink-0 flex-wrap items-center gap-2">
                    {publication.url && (
                      <a
                        href={publication.url}
                        target="_blank"
                        rel="noreferrer"
                        className="inline-flex items-center gap-1 text-xs text-violet-200 hover:text-violet-100"
                      >
                        <ExternalLink className="size-3.5" /> View post
                      </a>
                    )}
                    {publication.status === "scheduled" && (
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        onClick={() => handleCancel(publication.id)}
                        disabled={busy !== null}
                        className="h-7 border-white/10 bg-white/[0.03] px-2 text-xs"
                      >
                        {busy === `cancel:${publication.id}` ? (
                          <Loader2 className="size-3 animate-spin" />
                        ) : null}
                        Cancel
                      </Button>
                    )}
                  </div>
                </div>
              </li>
            ))}
          </ul>
        )}
      </SectionCard>

      <SectionCard
        title="Comments"
        description="Comments on published YouTube posts. Sync comments, reply and ignore."
        action={
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={handleSyncComments}
            disabled={busy !== null || !connected}
            className="border-white/10 bg-white/[0.03]"
          >
            {busy === "sync-comments" ? (
              <Loader2 className="size-3.5 animate-spin" />
            ) : (
              <MessageCircle className="size-3.5" />
            )}
            Sync comments
          </Button>
        }
      >
        {comments.length === 0 ? (
          <p className="text-sm leading-relaxed text-muted-foreground">
            No comments yet. After a YouTube post is published, click Sync comments.
          </p>
        ) : (
          <ul className="space-y-3">
            {comments.map((comment) => (
              <li
                key={comment.id}
                className="rounded-lg border border-white/[0.06] bg-black/15 px-3 py-3"
              >
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div className="min-w-0">
                    <p className="text-sm font-medium text-zinc-100">
                      {comment.author_name ?? "Viewer"}
                    </p>
                    <p className="text-[11px] text-muted-foreground">
                      {comment.content_title ?? "Content item"} ·{" "}
                      {formatDateTime(comment.published_at)}
                    </p>
                  </div>
                  <div className="flex items-center gap-2">
                    {comment.like_count !== null && (
                      <span className="inline-flex items-center gap-1 text-[11px] text-muted-foreground">
                        <Heart className="size-3" /> {formatCount(comment.like_count)}
                      </span>
                    )}
                    <StatusBadge status={comment.status} />
                  </div>
                </div>
                <p className="mt-2 whitespace-pre-wrap text-sm leading-relaxed text-zinc-200">
                  {comment.text}
                </p>
                {comment.status === "replied" && comment.reply_text && (
                  <div className="mt-2 rounded-md border border-emerald-400/15 bg-emerald-500/[0.06] px-3 py-2">
                    <p className="text-[11px] font-medium uppercase tracking-[0.12em] text-emerald-300/80">
                      Your reply
                    </p>
                    <p className="mt-1 whitespace-pre-wrap text-sm leading-relaxed text-emerald-100">
                      {comment.reply_text}
                    </p>
                  </div>
                )}
                {comment.status === "new" && (
                  <div className="mt-2.5 space-y-2">
                    <Textarea
                      value={replyDrafts[comment.id] ?? ""}
                      onChange={(event) =>
                        setReplyDrafts((current) => ({
                          ...current,
                          [comment.id]: event.target.value,
                        }))
                      }
                      rows={2}
                      maxLength={2000}
                      placeholder="Write a reply..."
                      className="border-white/[0.08] bg-black/25"
                    />
                    <div className="flex flex-wrap gap-2">
                      <Button
                        type="button"
                        size="sm"
                        onClick={() => handleReply(comment.id)}
                        disabled={busy !== null}
                        className="bg-zinc-50 text-zinc-950 hover:bg-zinc-200"
                      >
                        {busy === `reply:${comment.id}` ? (
                          <Loader2 className="size-3.5 animate-spin" />
                        ) : (
                          <Send className="size-3.5" />
                        )}
                        Reply
                      </Button>
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        onClick={() => handleIgnore(comment.id)}
                        disabled={busy !== null}
                        className="border-white/10 bg-white/[0.03]"
                      >
                        {busy === `ignore:${comment.id}` ? (
                          <Loader2 className="size-3.5 animate-spin" />
                        ) : null}
                        Ignore
                      </Button>
                    </div>
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}
      </SectionCard>

      {insights && (insights.research.creators > 0 || insights.research.top_videos.length > 0) && (
        <SectionCard
          title="From research"
          description="Creator outliers from the Research module."
        >
          <div className="mb-3 flex flex-wrap gap-2 text-xs text-zinc-300">
            <Badge variant="outline" className="border-white/10 bg-white/[0.04]">
              {insights.research.creators} creator{insights.research.creators === 1 ? "" : "s"}
            </Badge>
            <Badge variant="outline" className="border-white/10 bg-white/[0.04]">
              {insights.research.videos} video{insights.research.videos === 1 ? "" : "s"}
            </Badge>
            <Badge
              variant="outline"
              className="border-amber-400/25 bg-amber-500/10 text-amber-200"
            >
              {insights.research.outliers} outlier{insights.research.outliers === 1 ? "" : "s"}
            </Badge>
          </div>
          {insights.research.top_videos.length > 0 ? (
            <ul className="space-y-2">
              {insights.research.top_videos.map((video) => (
                <li
                  key={video.id}
                  className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-white/[0.06] bg-black/15 px-3 py-2.5"
                >
                  <div className="min-w-0">
                    <p className="truncate text-sm text-zinc-100">{video.title ?? "Untitled"}</p>
                    <p className="text-[11px] text-muted-foreground">{video.creator ?? "Creator"}</p>
                  </div>
                  <div className="flex items-center gap-3 text-xs text-zinc-300">
                    <span className="inline-flex items-center gap-1">
                      <Eye className="size-3.5 text-zinc-500" />
                      {formatCount(video.views)}
                    </span>
                    {video.outlier_score !== null && (
                      <Badge
                        variant="outline"
                        className="border-amber-400/25 bg-amber-500/10 text-amber-200"
                      >
                        {video.outlier_score.toFixed(1)}×
                      </Badge>
                    )}
                    {video.url && (
                      <a
                        href={video.url}
                        target="_blank"
                        rel="noreferrer"
                        className="text-violet-200 hover:text-violet-100"
                      >
                        <ExternalLink className="size-3.5" />
                      </a>
                    )}
                  </div>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-sm text-muted-foreground">No outlier videos yet.</p>
          )}
        </SectionCard>
      )}

      {!apiKeyConfigured && (
        <p className="flex items-start gap-2 text-xs leading-relaxed text-muted-foreground">
          <Link2 className="mt-0.5 size-3.5 shrink-0" />
          YOUTUBE_API_KEY is not set. Public research and API-key-only syncs stay off until you
          add it. YouTube publishing and comment replies use the connected YouTube account.
        </p>
      )}
    </div>
  );
}
