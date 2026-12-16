export interface ModuleInfo {
  title: string;
  phase: string;
  summary: string;
  capabilities: string[];
  tables: string[];
}

export const MODULES: Record<
  "footage" | "research" | "saved" | "content" | "insights" | "brandKit",
  ModuleInfo
> = {
  footage: {
    title: "Footage",
    phase: "Phase 2",
    summary:
      "Upload videos, sync Google Drive folders, transcribe audio, detect scenes and search all footage with natural language.",
    capabilities: [
      "Single and batch uploads to Cloudflare R2",
      "Google Drive OAuth and selected folder sync",
      "Thumbnails, low-resolution proxies and metadata with FFmpeg",
      "Word-level transcription with faster-whisper",
      "Scene detection, AI descriptions and categories with Gemini",
      "Semantic and visual search with pgvector",
    ],
    tables: [
      "footage_assets",
      "footage_folders",
      "footage_scenes",
      "transcript_segments",
      "footage_embeddings",
      "scene_embeddings",
    ],
  },
  research: {
    title: "Research",
    phase: "Phase 6",
    summary:
      "Track YouTube creators and find outlier videos relative to each creator's median views. Import a public video link or save a video as a reference link. Instagram and TikTok discovery stay unsupported because their APIs restrict third-party accounts.",
    capabilities: [
      "YouTube Data API v3 adapter (public metadata, API key in header)",
      "Creator sync job with background polling and manual resync",
      "Outlier score relative to the creator median (30 videos / 90 days, minimum 5)",
      "Sort by outlier score, views or publication date",
      "Import a public YouTube video link",
      "Save outliers to the Saved collection and add a YouTube link to References",
    ],
    tables: ["creators", "creator_videos", "saved_items"],
  },
  saved: {
    title: "Saved",
    phase: "Phase 6",
    summary:
      "One collection for outlier videos, editing blueprints, reference videos and content ideas. Create a content draft from a saved blueprint or turn a saved outlier video into a YouTube reference link.",
    capabilities: [
      "Save outlier videos from Research",
      "Save blueprints as templates from References",
      "Filter by type and remove items without touching the source",
      "Create a content draft from a saved blueprint",
      "Add a saved outlier video to References as a YouTube link",
    ],
    tables: ["saved_items", "edit_blueprints", "reference_videos", "content_items"],
  },
  content: {
    title: "Content",
    phase: "Phase 7",
    summary:
      "Create short-form drafts from analyzed references, match each blueprint shot to your own footage, edit the timeline in the Production Studio, apply a Brand Kit and render with FFmpeg.",
    capabilities: [
      "Reference recreation with your own footage",
      "Footage matching with missing-segment flags and manual clip picks",
      "Standardized JSON timeline",
      "Production Studio clip trims, volume and cut/fade transitions",
      "Caption text and style controls with a live preview",
      "Brand Kit apply: format, captions, logo, watermark and intro/outro in renders",
      "FFmpeg preview and final renders with MP4 download",
    ],
    tables: ["content_items", "renders", "edit_blueprints", "reference_videos", "brand_kits"],
  },
  insights: {
    title: "Insights",
    phase: "Phase 8",
    summary:
      "Track generated and published content, engagement by platform, top templates and the hooks that performed best. Publish renders to YouTube, sync performance and comments, and reply to viewers.",
    capabilities: [
      "YouTube publishing with OAuth and scheduled or immediate uploads",
      "Performance snapshots from YouTube or entered by hand for any platform",
      "Engagement by platform, top content, top templates and successful hooks",
      "Comment sync, replies and ignore workflow for YouTube posts",
      "Manual performance tracking for Instagram, TikTok and other platforms",
    ],
    tables: ["content_performance", "content_publications", "content_comments", "content_items", "creator_videos"],
  },
  brandKit: {
    title: "Brand Kit",
    phase: "Phase 7",
    summary:
      "Logos, colors, fonts, caption styles, watermarks and intro/outro elements that every render applies automatically.",
    capabilities: [
      "Logo, watermark and intro/outro uploads",
      "Brand colors and bundled fonts",
      "Caption style and text positioning",
      "Default video format",
      "Preferred editing styles",
      "Automatic application in the rendering engine",
    ],
    tables: ["brand_kits", "brand_assets"],
  },
};
