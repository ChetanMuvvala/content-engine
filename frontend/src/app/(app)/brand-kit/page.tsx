import { Palette } from "lucide-react";
import { BrandKitView } from "@/components/brand/brand-kit-view";
import { BackendError, backendFetch, getBackendHealth } from "@/lib/api/server";
import type { BrandKit, BrandKitListResponse, FeaturesHealth } from "@/lib/api/types";
import { requireSession } from "@/lib/auth";

export const metadata = { title: "Brand Kit" };

export default async function BrandKitPage() {
  const session = await requireSession();
  const token = session.accessToken;

  let initialKits: BrandKit[] = [];
  let initialError: string | null = null;
  try {
    const data = await backendFetch<BrandKitListResponse>("/api/v1/brand-kits", { token });
    initialKits = data.items;
  } catch (error) {
    initialError =
      error instanceof BackendError ? error.message : "Could not load brand kits.";
  }
  const health = await getBackendHealth();
  const features: FeaturesHealth | null = health?.checks.features ?? null;

  return (
    <div className="space-y-5">
      <div className="flex items-start gap-3">
        <div className="grid size-10 shrink-0 place-items-center rounded-xl border border-violet-400/20 bg-violet-500/10 text-violet-300">
          <Palette className="size-5" />
        </div>
        <div className="min-w-0">
          <h1 className="text-2xl font-semibold tracking-tight text-zinc-50">Brand Kit</h1>
          <p className="mt-1 max-w-2xl text-sm leading-relaxed text-muted-foreground">
            Colors, fonts, captions, logo, watermark, intro/outro and the default
            video format. Renders apply the selected kit automatically.
          </p>
        </div>
      </div>
      <BrandKitView
        initialKits={initialKits}
        initialError={initialError}
        storageReady={features ? features.storage.status === "configured" : true}
      />
    </div>
  );
}
