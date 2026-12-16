"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { toast } from "sonner";
import {
  ArrowLeft,
  ChevronRight,
  Cloud,
  FolderOpen,
  FolderPlus,
  Loader2,
  RefreshCw,
  Trash2,
  Unplug,
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import {
  addDriveFolder,
  browseDriveFolders,
  disconnectGoogleDrive,
  getDriveAuthorizeUrl,
  removeDriveFolder,
  syncDriveFolder,
} from "@/lib/actions/footage";
import type { DriveFolder, DriveFolderEntry } from "@/lib/api/types";
import { formatDate } from "@/lib/format";

interface DrivePanelProps {
  projectId: string;
  configured: boolean;
  configuredDetail: string | null;
  connected: boolean;
  accountLabel: string | null;
  folders: DriveFolder[];
  error: string | null;
  flash: string | null;
}

interface Crumb {
  id: string;
  name: string;
}

const ROOT: Crumb = { id: "root", name: "My Drive" };

export function DrivePanel({
  projectId,
  configured,
  configuredDetail,
  connected,
  accountLabel,
  folders,
  error,
  flash,
}: DrivePanelProps) {
  const router = useRouter();
  const [busy, setBusy] = useState<string | null>(null);
  const [browserOpen, setBrowserOpen] = useState(false);
  const [crumbs, setCrumbs] = useState<Crumb[]>([ROOT]);
  const [entries, setEntries] = useState<DriveFolderEntry[] | null>(null);
  const [browsing, setBrowsing] = useState(false);
  const [browseError, setBrowseError] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [watchSync, setWatchSync] = useState(false);

  // A Drive sync imports files in the background; refresh the page for a short while.
  useEffect(() => {
    if (!watchSync) return;
    const interval = setInterval(() => router.refresh(), 4000);
    const timeout = setTimeout(() => setWatchSync(false), 30000);
    return () => {
      clearInterval(interval);
      clearTimeout(timeout);
    };
  }, [watchSync, router]);

  async function loadEntries(parentId: string): Promise<boolean> {
    setBrowsing(true);
    setBrowseError(null);
    const result = await browseDriveFolders(parentId);
    setBrowsing(false);
    if (!result.ok) {
      setBrowseError(result.error);
      setEntries(null);
      return false;
    }
    setEntries(result.data.items);
    return true;
  }

  async function openBrowser() {
    setCrumbs([ROOT]);
    setEntries(null);
    setBrowserOpen(true);
    await loadEntries(ROOT.id);
  }

  async function enterFolder(entry: DriveFolderEntry) {
    const next = [...crumbs, { id: entry.id, name: entry.name }];
    setCrumbs(next);
    await loadEntries(entry.id);
  }

  async function goToCrumb(index: number) {
    const next = crumbs.slice(0, index + 1);
    setCrumbs(next);
    const target = next[next.length - 1];
    if (target) await loadEntries(target.id);
  }

  async function addCurrentFolder() {
    const current = crumbs[crumbs.length - 1];
    if (!current) return;
    setAdding(true);
    const result = await addDriveFolder({
      projectId,
      folderId: current.id,
      name: current.name,
      path: crumbs.map((crumb) => crumb.name).join(" / "),
    });
    setAdding(false);
    if (!result.ok) {
      toast.error(result.error);
      return;
    }
    toast.success("Folder added. Drive sync started.");
    setBrowserOpen(false);
    setWatchSync(true);
    router.refresh();
  }

  async function handleConnect() {
    setBusy("connect");
    const result = await getDriveAuthorizeUrl();
    if (!result.ok) {
      setBusy(null);
      toast.error(result.error);
      return;
    }
    window.location.assign(result.data.authorizeUrl);
  }

  async function handleDisconnect() {
    setBusy("disconnect");
    const result = await disconnectGoogleDrive();
    setBusy(null);
    if (!result.ok) {
      toast.error(result.error);
      return;
    }
    toast.success("Google Drive disconnected.");
    router.refresh();
  }

  async function handleSync(folderId: string) {
    setBusy(`sync:${folderId}`);
    const result = await syncDriveFolder(folderId);
    setBusy(null);
    if (!result.ok) {
      toast.error(result.error);
      return;
    }
    toast.success("Sync queued. New videos appear as they are imported.");
    setWatchSync(true);
    router.refresh();
  }

  async function handleRemove(folderId: string) {
    setBusy(`remove:${folderId}`);
    const result = await removeDriveFolder(folderId);
    setBusy(null);
    if (!result.ok) {
      toast.error(result.error);
      return;
    }
    toast.success("Folder removed. Stored footage is kept.");
    router.refresh();
  }

  return (
    <section className="flex h-full flex-col rounded-2xl border border-white/[0.07] bg-card/60 p-4">
      <div className="flex items-start justify-between gap-2">
        <div className="flex items-center gap-2.5">
          <div className="grid size-8 place-items-center rounded-lg border border-white/[0.07] bg-white/[0.03] text-sky-300">
            <Cloud className="size-4" />
          </div>
          <div>
            <h2 className="text-sm font-medium text-zinc-100">Google Drive</h2>
            <p className="text-xs text-muted-foreground">Import videos from a Drive folder</p>
          </div>
        </div>
        {!configured ? (
          <Badge variant="outline" className="border-amber-400/20 text-amber-200">
            Not configured
          </Badge>
        ) : connected ? (
          <Badge className="border-emerald-400/20 bg-emerald-500/15 text-emerald-300">
            Connected
          </Badge>
        ) : (
          <Badge variant="secondary" className="bg-white/[0.06] text-zinc-300">
            Disconnected
          </Badge>
        )}
      </div>

      {flash && (
        <p
          className={
            flash.includes("failed")
              ? "mt-3 rounded-lg border border-red-400/20 bg-red-500/[0.07] px-3 py-2 text-xs text-red-200"
              : "mt-3 rounded-lg border border-emerald-400/20 bg-emerald-500/[0.07] px-3 py-2 text-xs text-emerald-200"
          }
        >
          {flash}
        </p>
      )}
      {error && (
        <p className="mt-3 rounded-lg border border-red-400/20 bg-red-500/[0.07] px-3 py-2 text-xs text-red-200">
          {error}
        </p>
      )}

      {!configured ? (
        <div className="mt-3 space-y-1.5 text-xs leading-relaxed text-muted-foreground">
          <p>
            Drive sync needs a Google OAuth client on the backend. Add these values to
            the backend environment:
          </p>
          <ul className="list-disc space-y-0.5 pl-4 font-mono text-[11px] text-zinc-400">
            <li>GOOGLE_OAUTH_CLIENT_ID</li>
            <li>GOOGLE_OAUTH_CLIENT_SECRET</li>
            <li>INTEGRATION_ENCRYPTION_KEY</li>
          </ul>
          <p className="text-[11px] text-muted-foreground/80">
            Redirect URI for the OAuth client: {configuredDetail ?? "see docs/PHASE-2.md"}
          </p>
        </div>
      ) : !connected ? (
        <div className="mt-3 space-y-3">
          <p className="text-xs leading-relaxed text-muted-foreground">
            Connect a Google account to choose a folder. Videos are copied into
            your project footage and processed like uploads.
          </p>
          <Button
            size="sm"
            className="h-8 gap-1.5 bg-zinc-50 px-3 text-zinc-950 hover:bg-zinc-200"
            onClick={handleConnect}
            disabled={busy === "connect"}
          >
            {busy === "connect" ? (
              <Loader2 className="size-3.5 animate-spin" />
            ) : (
              <Cloud className="size-3.5" />
            )}
            Connect Google Drive
          </Button>
        </div>
      ) : (
        <div className="mt-3 flex flex-1 flex-col gap-3">
          <div className="flex items-center justify-between gap-2 text-xs">
            <span className="truncate text-muted-foreground">
              Connected as{" "}
              <span className="text-zinc-300">{accountLabel ?? "Google account"}</span>
            </span>
            <Button
              variant="ghost"
              size="xs"
              className="shrink-0 text-muted-foreground hover:text-red-300"
              onClick={handleDisconnect}
              disabled={busy === "disconnect"}
            >
              {busy === "disconnect" ? (
                <Loader2 className="size-3 animate-spin" />
              ) : (
                <Unplug className="size-3" />
              )}
              Disconnect
            </Button>
          </div>

          <Button
            variant="outline"
            size="sm"
            className="h-8 w-fit gap-1.5 border-white/10 bg-white/[0.03]"
            onClick={openBrowser}
          >
            <FolderPlus className="size-3.5" />
            Add folder
          </Button>

          {folders.length === 0 ? (
            <p className="text-xs leading-relaxed text-muted-foreground">
              No Drive folders in this project yet. Add a folder to import its
              videos.
            </p>
          ) : (
            <ul className="space-y-1.5">
              {folders.map((folder) => (
                <li
                  key={folder.id}
                  className="flex items-center justify-between gap-2 rounded-lg border border-white/[0.06] bg-white/[0.02] px-2.5 py-2"
                >
                  <div className="min-w-0">
                    <p className="truncate text-xs font-medium text-zinc-200">
                      {folder.name ?? folder.provider_folder_id}
                    </p>
                    <p className="truncate text-[11px] text-muted-foreground">
                      {folder.last_synced_at
                        ? `Synced ${formatDate(folder.last_synced_at)}`
                        : "Not synced yet"}
                    </p>
                  </div>
                  <div className="flex shrink-0 items-center gap-0.5">
                    <Button
                      variant="ghost"
                      size="icon-xs"
                      title="Sync again"
                      aria-label={`Sync ${folder.name ?? "folder"}`}
                      onClick={() => handleSync(folder.id)}
                      disabled={busy === `sync:${folder.id}`}
                    >
                      {busy === `sync:${folder.id}` ? (
                        <Loader2 className="size-3 animate-spin" />
                      ) : (
                        <RefreshCw className="size-3" />
                      )}
                    </Button>
                    <Button
                      variant="ghost"
                      size="icon-xs"
                      title="Remove folder"
                      aria-label={`Remove ${folder.name ?? "folder"}`}
                      className="hover:text-red-300"
                      onClick={() => handleRemove(folder.id)}
                      disabled={busy === `remove:${folder.id}`}
                    >
                      {busy === `remove:${folder.id}` ? (
                        <Loader2 className="size-3 animate-spin" />
                      ) : (
                        <Trash2 className="size-3" />
                      )}
                    </Button>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}

      <Dialog open={browserOpen} onOpenChange={setBrowserOpen}>
        <DialogContent className="sm:max-w-lg">
          <DialogHeader>
            <DialogTitle>Choose a Drive folder</DialogTitle>
            <DialogDescription>
              Only direct video files in the selected folder are imported. Existing
              files are skipped on later syncs.
            </DialogDescription>
          </DialogHeader>

          <div className="flex flex-wrap items-center gap-1 text-xs">
            {crumbs.length > 1 && (
              <Button
                variant="ghost"
                size="icon-xs"
                aria-label="Back"
                onClick={() => goToCrumb(crumbs.length - 2)}
              >
                <ArrowLeft className="size-3" />
              </Button>
            )}
            {crumbs.map((crumb, index) => (
              <span key={`${crumb.id}-${index}`} className="flex items-center gap-1">
                {index > 0 && <ChevronRight className="size-3 text-muted-foreground" />}
                <button
                  type="button"
                  className={
                    index === crumbs.length - 1
                      ? "font-medium text-zinc-100"
                      : "text-muted-foreground hover:text-zinc-200"
                  }
                  onClick={() => goToCrumb(index)}
                >
                  {crumb.name}
                </button>
              </span>
            ))}
          </div>

          <div className="h-60 overflow-y-auto rounded-lg border border-white/[0.07] bg-white/[0.02]">
            {browsing ? (
              <div className="flex h-full items-center justify-center gap-2 text-xs text-muted-foreground">
                <Loader2 className="size-4 animate-spin" /> Loading folders…
              </div>
            ) : browseError ? (
              <p className="p-4 text-xs text-red-300">{browseError}</p>
            ) : entries && entries.length > 0 ? (
              <ul className="divide-y divide-white/[0.05]">
                {entries.map((entry) => (
                  <li key={entry.id}>
                    <button
                      type="button"
                      className="flex w-full items-center gap-2.5 px-3 py-2.5 text-left text-sm text-zinc-200 transition-colors hover:bg-white/[0.04]"
                      onClick={() => enterFolder(entry)}
                    >
                      <FolderOpen className="size-4 shrink-0 text-amber-300/80" />
                      <span className="truncate">{entry.name}</span>
                    </button>
                  </li>
                ))}
              </ul>
            ) : (
              <div className="flex h-full items-center justify-center px-4 text-center text-xs text-muted-foreground">
                This folder has no subfolders.
              </div>
            )}
          </div>

          <DialogFooter>
            <Button variant="outline" onClick={() => setBrowserOpen(false)}>
              Cancel
            </Button>
            <Button
              className="gap-1.5 bg-zinc-50 text-zinc-950 hover:bg-zinc-200"
              onClick={addCurrentFolder}
              disabled={adding || browsing}
            >
              {adding && <Loader2 className="size-3.5 animate-spin" />}
              Sync this folder
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </section>
  );
}
