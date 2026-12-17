// Typed API contracts. These mirror the Pydantic schemas in backend/app/schemas.

export type ProjectStatus = "active" | "archived";

export interface Project {
  id: string;
  user_id: string;
  name: string;
  description: string | null;
  status: ProjectStatus;
  created_at: string;
  updated_at: string;
}

export interface ProjectListResponse {
  items: Project[];
  total: number;
}

export interface ProjectCreateInput {
  name: string;
  description?: string | null;
}

export interface ProjectUpdateInput {
  name?: string;
  description?: string | null;
  status?: ProjectStatus;
}

export interface ApiErrorBody {
  error: {
    code: string;
    message: string;
    details?: unknown;
  };
}

export type FeatureStatus = "configured" | "not_configured" | "disabled";

export interface FeatureHealth {
  status: FeatureStatus;
  detail: string | null;
}

export interface FeaturesHealth {
  storage: FeatureHealth;
  transcription: FeatureHealth;
  embeddings: FeatureHealth;
  ai: FeatureHealth;
  google_drive: FeatureHealth;
  youtube?: FeatureHealth;
  youtube_publishing?: FeatureHealth;
}

export interface HealthResponse {
  status: "ok" | "degraded" | "unhealthy";
  service: string;
  version: string;
  environment: string;
  timestamp: string;
  checks: {
    database: {
      status: "ok" | "degraded" | "error" | "not_configured";
      latency_ms: number | null;
      schema_ready: boolean | null;
      message: string | null;
    };
    auth: {
      status: "configured" | "not_configured";
      methods: string[];
    };
    features?: FeaturesHealth | null;
  };
}

export type JobStatus = "queued" | "running" | "succeeded" | "failed" | "canceled";

export interface JobBrief {
  id: string;
  kind: string;
  status: JobStatus;
  progress: number;
  error: string | null;
}

export interface Job {
  id: string;
  user_id: string;
  project_id: string | null;
  kind: string;
  status: JobStatus;
  progress: number;
  attempts: number;
  max_attempts: number;
  dedupe_key: string | null;
  entity_type: string | null;
  entity_id: string | null;
  payload: Record<string, unknown>;
  result: Record<string, unknown> | null;
  error: string | null;
  worker_id: string | null;
  locked_at: string | null;
  run_after: string | null;
  started_at: string | null;
  finished_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface JobListResponse {
  items: Job[];
  total: number;
}

export type FootageStatus = "pending" | "processing" | "ready" | "failed";
export type FootageOrientation = "landscape" | "portrait" | "square" | "unknown";
export type FootageSourceType = "upload" | "google_drive" | "clip";

export interface FootageAsset {
  id: string;
  user_id: string;
  project_id: string;
  folder_id: string | null;
  parent_footage_id: string | null;
  source_type: FootageSourceType;
  filename: string;
  mime_type: string | null;
  size_bytes: number | null;
  content_sha256: string | null;
  source_file_id: string | null;
  storage_location: string;
  original_storage_key: string | null;
  proxy_storage_key: string | null;
  thumbnail_storage_key: string | null;
  duration_seconds: number | null;
  width: number | null;
  height: number | null;
  fps: number | null;
  orientation: FootageOrientation;
  status: FootageStatus;
  processing_error: string | null;
  title: string | null;
  description: string | null;
  category: string | null;
  tags: string[];
  language: string | null;
  transcript_text: string | null;
  metadata: Record<string, unknown>;
  created_at: string;
  updated_at: string;
  job: JobBrief | null;
}

export interface FootageListResponse {
  items: FootageAsset[];
  total: number;
}

export interface SearchResultItem extends FootageAsset {
  similarity: number;
}

export interface SearchResponse {
  query: string;
  semantic: boolean;
  items: SearchResultItem[];
  total: number;
}

export interface UploadTarget {
  url: string;
  method: string;
  headers: Record<string, string>;
  expires_in_seconds: number;
  storage_key: string;
}

export interface UploadResponse {
  asset: FootageAsset;
  upload: UploadTarget;
}

export interface CompleteUploadResponse {
  asset: FootageAsset;
  job: Job | null;
}

export interface FootageUpdateInput {
  title?: string | null;
  description?: string | null;
  category?: string | null;
  tags?: string[] | null;
}

export interface FootageScene {
  id: string;
  footage_id: string;
  scene_index: number;
  start_seconds: number;
  end_seconds: number;
  description: string | null;
  shot_type: string | null;
  camera_motion: string | null;
  thumbnail_storage_key: string | null;
  metadata: Record<string, unknown>;
  created_at: string;
}

export interface ScenesResponse {
  items: FootageScene[];
  total: number;
}

export interface TranscriptSegment {
  id: string;
  footage_id: string;
  segment_index: number;
  start_seconds: number;
  end_seconds: number;
  text: string;
  words: Array<Record<string, unknown>>;
  language: string | null;
  created_at: string;
}

export interface TranscriptResponse {
  footage_id: string;
  language: string | null;
  text: string | null;
  items: TranscriptSegment[];
  total: number;
}

export type CleanupCutKind = "pause" | "filler" | "repeated_start" | "silence";

export interface CleanupCut {
  id: string;
  kind: CleanupCutKind;
  start_seconds: number;
  end_seconds: number;
  label: string;
  detail: string;
  text: string | null;
}

export interface CleanupAudioSettings {
  denoise: boolean;
  high_pass: boolean;
  normalize: boolean;
  noise_reduction_db: number;
  high_pass_hz: number;
  target_lufs: number;
  true_peak_db: number;
}

export interface CleanupPlan {
  footage_id: string;
  duration_seconds: number;
  cuts: CleanupCut[];
  removed_seconds: number;
  keep_seconds: number;
  audio: CleanupAudioSettings;
  has_word_timestamps: boolean;
  notes: string[];
}

export interface CleanupApplyInput {
  cuts: Array<{ start_seconds: number; end_seconds: number }>;
  audio: CleanupAudioSettings;
}

export interface CleanupApplyResponse {
  asset: FootageAsset;
  job: Job;
  removed_seconds: number;
  cuts_applied: number;
}

export interface IntegrationOut {
  provider: string;
  status: "connected" | "disconnected" | "error";
  account_label: string | null;
  scopes: string[];
  connected_at: string | null;
  updated_at: string;
}

export interface IntegrationListResponse {
  items: IntegrationOut[];
}

export interface DriveFolderEntry {
  id: string;
  name: string;
}

export interface DriveFolderBrowseResponse {
  parent_id: string;
  items: DriveFolderEntry[];
}

export interface DriveFolder {
  id: string;
  user_id: string;
  project_id: string;
  provider: string;
  provider_folder_id: string;
  name: string | null;
  path: string | null;
  sync_enabled: boolean;
  last_scanned_at: string | null;
  last_synced_at: string | null;
  metadata: Record<string, unknown>;
  created_at: string;
  updated_at: string;
}

export interface DriveFolderListResponse {
  items: DriveFolder[];
}

export interface DriveFolderAddResponse {
  folder: DriveFolder;
  job: Job;
}

export type ClipContentType =
  | "hook"
  | "educational"
  | "story"
  | "reaction"
  | "cta"
  | "insight"
  | "other";

export type SuggestedClipStatus = "suggested" | "approved" | "rejected";

export interface SuggestedClip {
  id: string;
  user_id: string;
  project_id: string;
  source_footage_id: string;
  footage_id: string | null;
  start_seconds: number;
  end_seconds: number;
  title: string;
  description: string | null;
  content_type: ClipContentType;
  transcript_excerpt: string | null;
  score: number | null;
  rationale: string | null;
  status: SuggestedClipStatus;
  metadata: Record<string, unknown>;
  created_at: string;
  updated_at: string;
  job: JobBrief | null;
}

export interface SuggestedClipListResponse {
  items: SuggestedClip[];
  total: number;
}

export interface SuggestClipsResponse {
  source_footage_id: string;
  job: Job;
}

export interface ApproveSuggestedClipResponse {
  clip: SuggestedClip;
  job: Job | null;
}

export type ReferenceAnalysisStatus = "pending" | "processing" | "ready" | "failed";
export type ReferenceOrientation = "landscape" | "portrait" | "square" | "unknown";
export type BlueprintStatus = "draft" | "ready" | "failed";

export interface BlueprintBrief {
  id: string;
  user_id: string;
  reference_video_id: string;
  project_id: string | null;
  name: string;
  schema_version: string;
  version: number;
  status: BlueprintStatus;
  is_template: boolean;
  created_at: string;
  updated_at: string;
}

export interface ReferenceVideo {
  id: string;
  user_id: string;
  project_id: string | null;
  title: string | null;
  platform: string;
  source_url: string | null;
  source_video_id: string | null;
  storage_location: string;
  original_storage_key: string | null;
  proxy_storage_key: string | null;
  thumbnail_storage_key: string | null;
  mime_type: string | null;
  size_bytes: number | null;
  content_sha256: string | null;
  duration_seconds: number | null;
  width: number | null;
  height: number | null;
  fps: number | null;
  orientation: ReferenceOrientation;
  analysis_status: ReferenceAnalysisStatus;
  analysis_error: string | null;
  metadata: Record<string, unknown>;
  created_at: string;
  updated_at: string;
  job: JobBrief | null;
  latest_blueprint: BlueprintBrief | null;
}

export interface ReferenceListResponse {
  items: ReferenceVideo[];
  total: number;
}

export interface ReferenceUploadResponse {
  reference: ReferenceVideo;
  upload: UploadTarget;
}

export interface CompleteReferenceUploadResponse {
  reference: ReferenceVideo;
}

export interface AnalyzeReferenceResponse {
  reference_video_id: string;
  job: Job;
}

export interface BlueprintCanvas {
  width: number;
  height: number;
  fps: number;
  aspect_ratio: string;
}

export interface BlueprintSummary {
  topic: string;
  hook: string;
  conclusion: string;
  structure: string[];
}

export interface BlueprintPacing {
  cuts_per_minute: number;
  median_cut_seconds: number;
  opening_cut_seconds: number;
}

export interface BlueprintFraming {
  subject: string;
  screen_position: "left" | "center" | "right" | "unknown";
  headroom: number | null;
  face_coverage: number | null;
}

export interface BlueprintCameraMotion {
  type: string;
  intensity: number;
}

export interface BlueprintZoom {
  start_scale: number;
  end_scale: number;
}

export interface BlueprintTransition {
  type: string;
  duration_seconds: number;
}

export interface BlueprintOnScreenText {
  text: string;
  role: string;
  position: { x: number; y: number };
  font: { family_class: string; uppercase: boolean; size_ratio: number };
  animation: string;
  color: string;
  highlight_color: string | null;
  start_seconds: number;
  end_seconds: number;
}

export interface BlueprintSegmentAudio {
  speech: boolean;
  music: boolean;
  beat_markers: number[];
  sfx: Array<Record<string, unknown>>;
}

export interface BlueprintSegmentContent {
  transcript: string;
  role: string;
}

export interface ReplacementRequirement {
  semantic_query: string;
  visual_query: string;
  must_include: string[];
  avoid: string[];
  orientation: "portrait" | "landscape" | "square" | "any";
  min_source_seconds: number;
  energy: "low" | "medium" | "high";
}

export interface BlueprintSegmentMeasured {
  palette?: string[];
  brightness?: number | null;
  face_count?: number;
  shot_scale?: string | null;
  face_coverage?: number | null;
  motion_energy?: number | null;
  zoom_delta?: number | null;
}

export interface BlueprintSegment {
  index: number;
  start_seconds: number;
  end_seconds: number;
  duration_seconds: number;
  shot_type: string;
  framing: BlueprintFraming;
  camera_motion: BlueprintCameraMotion;
  zoom: BlueprintZoom;
  transition_in: BlueprintTransition;
  transition_out: BlueprintTransition;
  on_screen_text: BlueprintOnScreenText[];
  audio: BlueprintSegmentAudio;
  content: BlueprintSegmentContent;
  replacement_requirement: ReplacementRequirement;
  measured: BlueprintSegmentMeasured;
}

export interface BlueprintCaptions {
  present: boolean;
  style: { preset: string; uppercase: boolean };
  summary: string;
}

export interface BlueprintAudioSummary {
  has_voiceover: boolean;
  music_bpm: number | null;
  music_style: string | null;
  sfx_count: number;
  background_audio_present: boolean;
  background_db: number | null;
}

export interface BlueprintDocument {
  schema_version: string;
  duration_seconds: number;
  canvas: BlueprintCanvas;
  summary: BlueprintSummary;
  pacing: BlueprintPacing;
  segments: BlueprintSegment[];
  captions: BlueprintCaptions;
  audio_summary: BlueprintAudioSummary;
  metadata: Record<string, unknown>;
}

export interface EditBlueprint extends BlueprintBrief {
  blueprint: BlueprintDocument;
}

// Phase 5 - Recreation engine (content items, timelines, renders)

export type ContentStatus =
  | "draft"
  | "matching"
  | "ready_to_render"
  | "rendering"
  | "review"
  | "approved"
  | "exported"
  | "failed";

export type RenderStatus = "queued" | "processing" | "ready" | "failed" | "canceled";

export interface TimelineCanvas {
  width: number;
  height: number;
  fps: number;
  aspect_ratio: string;
  background: string;
}

export interface TimelineSource {
  type: "footage";
  footage_id: string;
  scene_id: string | null;
  storage_location: string;
  storage_key: string | null;
  source_start_seconds: number;
  source_end_seconds: number;
}

export interface TimelineZoomPoint {
  at_seconds: number;
  scale: number;
}

export interface TimelineTransition {
  type: string;
  duration_seconds: number;
}

export interface TimelineClip {
  id: string;
  track_id: string;
  source: TimelineSource;
  timeline_start_seconds: number;
  timeline_end_seconds: number;
  fit: string;
  transform: { x: number; y: number; scale: number };
  zoom: TimelineZoomPoint[];
  speed: number;
  volume: number;
  transition_out: TimelineTransition;
}

export interface TimelineCaptionPosition {
  x: number;
  y: number;
  anchor: string;
}

export interface TimelineCaptionStyle {
  preset: string;
  font_family: string;
  font_size: number;
  font_weight: number;
  color: string;
  stroke_color: string;
  stroke_width: number;
  background: string | null;
  highlight_color: string | null;
  uppercase: boolean;
  max_words_per_line: number;
}

export interface TimelineCaptionSegment {
  start_seconds: number;
  end_seconds: number;
  text: string;
  words?: Array<{ word: string; start: number; end: number }>;
  position: TimelineCaptionPosition;
  animation?: { in: string; out: string };
  highlight?: { mode: string; color: string | null };
}

export interface TimelineOverlay {
  id: string;
  asset_kind: string;
  brand_asset_id: string | null;
  storage_key: string | null;
  start_seconds: number;
  end_seconds: number;
  position: TimelineCaptionPosition;
  size: { width: number };
  opacity: number;
}

export interface TimelineMissingSegment {
  segment_index: number;
  role: string;
  reason: string;
  semantic_query: string;
  visual_query: string;
  best_score: number | null;
}

export type StyleFamily = "talking_head" | "tof";
export type StyleEngine = "hyperframes" | "python";

export interface TimelineStyle {
  id: string;
  family: StyleFamily;
  engine: StyleEngine | null;
  params: Record<string, unknown>;
}

export interface TimelineDocument {
  schema_version: string;
  duration_seconds: number;
  canvas: TimelineCanvas;
  tracks: Array<{ id: string; type: string }>;
  clips: TimelineClip[];
  captions: {
    style: TimelineCaptionStyle;
    segments: TimelineCaptionSegment[];
  };
  overlays: TimelineOverlay[];
  audio: Record<string, unknown>;
  brand: { brand_kit_id: string | null; applied: string[] };
  style?: TimelineStyle | null;
  missing_segments: TimelineMissingSegment[];
  metadata: Record<string, unknown>;
}

// Named style registry (Phase 9)

export interface StylePreviewInfo {
  sample_kind: "reference_video" | "none";
  has_reference_video: boolean;
  has_poster: boolean;
  duration_seconds: number | null;
  width: number | null;
  height: number | null;
  live_preview: boolean;
  live_preview_seconds: number;
  live_preview_max_edge: number;
}

export interface StyleSummary {
  id: string;
  name: string;
  family: StyleFamily;
  engine: StyleEngine;
  tagline: string;
  description: string;
  features: string[];
  inputs: string[];
  built: boolean;
  source: string;
  preview: StylePreviewInfo;
}

export interface StyleListResponse {
  items: StyleSummary[];
  total: number;
}

export type StylePreviewStatus = "queued" | "processing" | "ready" | "failed";

export interface StylePreview {
  id: string;
  user_id: string;
  project_id: string;
  footage_id: string;
  style_id: string;
  job_id: string | null;
  status: StylePreviewStatus;
  progress: number;
  storage_key: string | null;
  duration_seconds: number | null;
  width: number | null;
  height: number | null;
  plan: Record<string, unknown>;
  error: string | null;
  created_at: string;
  updated_at: string;
  job: JobBrief | null;
}

export interface StylePreviewJobResponse {
  preview: StylePreview;
  job: Job;
}

export interface StyleEdit {
  id: string;
  user_id: string;
  project_id: string;
  footage_id: string;
  style_id: string;
  song_id: string | null;
  job_id: string | null;
  title: string;
  options: Record<string, string>;
  cut_dead_space: boolean;
  status: StylePreviewStatus;
  progress: number;
  storage_key: string | null;
  duration_seconds: number | null;
  width: number | null;
  height: number | null;
  plan: Record<string, unknown>;
  error: string | null;
  created_at: string;
  updated_at: string;
  job: JobBrief | null;
}

export interface StyleEditJobResponse {
  edit: StyleEdit;
  job: Job;
}

export interface StyleEditListResponse {
  items: StyleEdit[];
  total: number;
}

export type StyleSongStatus = "uploading" | "ready" | "failed";

export interface StyleSong {
  id: string;
  filename: string;
  mime_type: string | null;
  size_bytes: number | null;
  status: StyleSongStatus;
  duration_seconds: number | null;
  bpm: number | null;
  beats: number[];
  downbeats: number[];
  error: string | null;
  created_at: string;
  updated_at: string;
}

export interface StyleSongUploadTarget {
  url: string;
  method: string;
  headers: Record<string, string>;
  expires_in_seconds: number;
  storage_key: string;
}

export interface StyleSongUploadResponse {
  song: StyleSong;
  upload: StyleSongUploadTarget;
}

export interface StyleRecipeAlternate {
  style_id: string;
  style_name: string;
  score: number;
}

export interface StyleRecipe {
  blueprint_id: string | null;
  style_id: string;
  style_name: string;
  family: StyleFamily;
  engine: StyleEngine;
  confidence: number;
  reasons: string[];
  params: {
    cut_every_seconds: number;
    cuts_per_minute: number;
    opening_shot_seconds: number;
    zoom_punch: number;
    captions: {
      present: boolean;
      preset: string;
      uppercase: boolean;
    };
    music: {
      present: boolean;
      bpm: number | null;
      style: string | null;
    };
    aspect_ratio: string;
    duration_seconds: number;
  };
  alternates: StyleRecipeAlternate[];
}

export interface MatchCandidate {
  candidate_id: string;
  footage_id: string;
  scene_id: string | null;
  footage_title: string;
  filename: string;
  footage_duration_seconds: number | null;
  width: number | null;
  height: number | null;
  orientation: string;
  source_start_seconds: number;
  source_end_seconds: number;
  scene_start_seconds: number | null;
  scene_end_seconds: number | null;
  text_similarity: number;
  visual_similarity: number;
  duration_fit: number;
  score: number;
  unused: boolean;
}

export interface MatchSegment {
  segment_index: number;
  role: string;
  duration_seconds: number;
  semantic_query: string;
  visual_query: string;
  selected_candidate_id: string | null;
  missing: boolean;
  reason: string | null;
  best_score: number | null;
  candidates: MatchCandidate[];
}

export interface ContentMatches {
  segments: MatchSegment[];
  matched_count: number;
  missing_count: number;
  text_model: string;
  image_model: string;
  matched_at: string;
  notes: string[];
}

export interface Render {
  id: string;
  user_id: string;
  content_item_id: string;
  job_id: string | null;
  status: RenderStatus;
  progress: number;
  output_storage_key: string | null;
  thumbnail_storage_key: string | null;
  duration_seconds: number | null;
  size_bytes: number | null;
  error: string | null;
  timeline_snapshot: Record<string, unknown>;
  render_options: Record<string, unknown>;
  created_at: string;
  started_at: string | null;
  completed_at: string | null;
  job: JobBrief | null;
}

export interface ContentItem {
  id: string;
  user_id: string;
  project_id: string | null;
  title: string;
  reference_video_id: string | null;
  blueprint_id: string | null;
  brand_kit_id: string | null;
  timeline: TimelineDocument | Record<string, unknown>;
  status: ContentStatus;
  thumbnail_storage_key: string | null;
  error: string | null;
  metadata: Record<string, unknown>;
  created_at: string;
  updated_at: string;
  job: JobBrief | null;
  latest_render: Render | null;
  matches: ContentMatches | null;
}

export interface ContentListResponse {
  items: ContentItem[];
  total: number;
}

export interface MatchContentResponse {
  content_item_id: string;
  job: Job;
}

export interface RenderContentResponse {
  render: Render;
  job: Job;
}

export interface RenderRetryResponse {
  render: Render;
  job: Job;
}

export interface RenderListResponse {
  items: Render[];
  total: number;
}

export type ResearchPlatform = "youtube" | "instagram" | "tiktok";
export type OutlierLabel = "outlier" | "above_average" | "normal" | "unrated";
export type ResearchVideoSort = "outlier" | "views" | "date";
export type SavedItemType =
  | "reference_video"
  | "outlier_video"
  | "edit_blueprint"
  | "content_idea"
  | "editing_template";

export interface Creator {
  id: string;
  user_id: string;
  project_id: string | null;
  platform: ResearchPlatform;
  platform_account_id: string;
  handle: string | null;
  display_name: string | null;
  profile_url: string | null;
  avatar_url: string | null;
  follower_count: number | null;
  median_views: number | null;
  median_engagement_rate: number | null;
  status: string;
  last_synced_at: string | null;
  sync_error: string | null;
  metadata: Record<string, unknown>;
  created_at: string;
  updated_at: string;
  video_count: number;
  job: JobBrief | null;
}

export interface CreatorListResponse {
  items: Creator[];
  total: number;
}

export interface CreatorSyncResponse {
  creator_id: string;
  job: Job;
}

export interface CreatorBrief {
  id: string;
  platform: ResearchPlatform;
  handle: string | null;
  display_name: string | null;
  profile_url: string | null;
  avatar_url: string | null;
  follower_count: number | null;
  median_views: number | null;
}

export interface ResearchVideo {
  id: string;
  user_id: string;
  creator_id: string;
  platform: ResearchPlatform;
  platform_video_id: string;
  url: string | null;
  title: string | null;
  description: string | null;
  thumbnail_url: string | null;
  published_at: string | null;
  duration_seconds: number | null;
  views: number | null;
  likes: number | null;
  comments: number | null;
  shares: number | null;
  saves: number | null;
  engagement_rate: number | null;
  outlier_score: number | null;
  outlier_label: OutlierLabel;
  metrics_collected_at: string | null;
  created_at: string;
  updated_at: string;
  creator: CreatorBrief;
  saved: boolean;
}

export interface ResearchStats {
  creators: number;
  videos: number;
  outliers: number;
  above_average: number;
}

export interface VideoListResponse {
  items: ResearchVideo[];
  total: number;
  stats: ResearchStats;
}

export interface ImportVideoResponse {
  video: ResearchVideo;
  creator: Creator;
  job: Job | null;
}

export interface VideoReferenceResponse {
  reference: ReferenceVideo;
}

export interface SavedItem {
  id: string;
  user_id: string;
  project_id: string | null;
  item_type: SavedItemType;
  title: string;
  notes: string | null;
  reference_video_id: string | null;
  creator_video_id: string | null;
  edit_blueprint_id: string | null;
  content_item_id: string | null;
  data: Record<string, unknown>;
  created_at: string;
}

export interface SavedListResponse {
  items: SavedItem[];
  total: number;
}

export interface Profile {
  id: string;
  email: string | null;
  full_name: string | null;
  avatar_url: string | null;
  created_at: string;
  updated_at: string;
}

// Phase 7 - Brand Kit and Production Studio

export type BrandCaptionPreset = "bold_block" | "word_highlight" | "minimal" | "none";
export type BrandFontFamily = "DejaVu Sans" | "DejaVu Serif" | "DejaVu Sans Mono";
export type BrandAnchor =
  | "center"
  | "top"
  | "bottom"
  | "top_left"
  | "top_right"
  | "bottom_left"
  | "bottom_right";
export type BrandAssetKind = "logo" | "watermark" | "intro" | "outro" | "font";

export interface BrandColors {
  primary: string;
  secondary: string;
  background: string;
  text: string;
  highlight: string;
}

export interface BrandFonts {
  heading: BrandFontFamily;
  body: BrandFontFamily;
  caption: BrandFontFamily;
}

export interface BrandCaptionStyle {
  preset: BrandCaptionPreset;
  font_family: BrandFontFamily;
  font_size: number;
  font_weight: number;
  color: string;
  stroke_color: string;
  stroke_width: number;
  background: string;
  uppercase: boolean;
  max_words_per_line: number;
  highlight_color: string;
}

export interface BrandTextPosition {
  x: number;
  y: number;
  anchor: BrandAnchor;
}

export interface BrandOverlaySlot {
  enabled: boolean;
  asset_id: string | null;
  position: BrandTextPosition;
  width: number;
  opacity: number;
}

export interface BrandIntroOutro {
  intro_asset_id: string | null;
  outro_asset_id: string | null;
  use_intro: boolean;
  use_outro: boolean;
}

export interface BrandDefaultFormat {
  aspect_ratio: "9:16" | "16:9" | "1:1" | "4:5";
  fps: number;
  background: string;
}

export interface BrandEditingStyle {
  default_transition: "cut" | "fade";
  transition_duration: number;
}

export interface BrandAsset {
  id: string;
  user_id: string;
  brand_kit_id: string;
  kind: BrandAssetKind;
  name: string;
  storage_key: string;
  mime_type: string | null;
  size_bytes: number | null;
  metadata: Record<string, unknown>;
  created_at: string;
}

export interface BrandKit {
  id: string;
  user_id: string;
  project_id: string | null;
  name: string;
  is_default: boolean;
  colors: BrandColors;
  fonts: BrandFonts;
  caption_style: BrandCaptionStyle;
  text_position: BrandTextPosition;
  logo: BrandOverlaySlot;
  watermark: BrandOverlaySlot;
  intro_outro: BrandIntroOutro;
  default_format: BrandDefaultFormat;
  editing_style: BrandEditingStyle;
  assets: BrandAsset[];
  created_at: string;
  updated_at: string;
}

export interface BrandKitListResponse {
  items: BrandKit[];
  total: number;
}

export interface BrandAssetUploadResponse {
  asset: BrandAsset;
  upload: {
    url: string;
    method: string;
    headers: Record<string, string>;
    expires_in_seconds: number;
    storage_key: string;
  };
}

export interface BrandAssetListResponse {
  items: BrandAsset[];
  total: number;
}

// Production Studio edit payloads (server action input shapes).

export interface StudioTransition {
  type: "cut" | "fade";
  durationSeconds: number;
}

export interface StudioClipEdit {
  clipId: string;
  sourceStartSeconds?: number | null;
  sourceEndSeconds?: number | null;
  volume?: number | null;
  transitionOut?: StudioTransition | null;
}

export interface StudioCaptionInput {
  startSeconds: number;
  endSeconds: number;
  text: string;
}

export interface StudioCaptionStyleUpdate {
  preset?: BrandCaptionPreset;
  fontFamily?: BrandFontFamily;
  fontSize?: number;
  fontWeight?: number;
  color?: string;
  strokeColor?: string;
  strokeWidth?: number;
  background?: string;
  highlightColor?: string;
  uppercase?: boolean;
  maxWordsPerLine?: number;
}

export interface StudioTimelineEdits {
  clipEdits?: StudioClipEdit[];
  captions?: StudioCaptionInput[];
  captionStyle?: StudioCaptionStyleUpdate;
}

// --------------------------------------------------------------------------- //
// Phase 8 - Insights and automation
// --------------------------------------------------------------------------- //

export type InsightPlatform = "youtube" | "instagram" | "tiktok" | "other";
export type PublishPlatform = "youtube" | "instagram" | "tiktok";
export type PublicationStatus =
  | "scheduled"
  | "publishing"
  | "published"
  | "failed"
  | "canceled";
export type CommentStatus = "new" | "replied" | "ignored";
export type PostPrivacy = "private" | "unlisted" | "public";

export interface ConnectResponse {
  provider: string;
  authorize_url: string;
}

export interface PerformanceSnapshot {
  id: string;
  user_id: string;
  content_item_id: string | null;
  platform: InsightPlatform;
  platform_post_id: string | null;
  url: string | null;
  published_at: string | null;
  captured_at: string;
  views: number | null;
  likes: number | null;
  comments: number | null;
  shares: number | null;
  saves: number | null;
  engagement_rate: number | null;
  source: string;
  raw_metrics: Record<string, unknown>;
  created_at: string;
}

export interface PerformanceSyncResponse {
  job: Job;
  publications: number;
}

export interface Publication {
  id: string;
  user_id: string;
  content_item_id: string;
  render_id: string | null;
  platform: PublishPlatform;
  status: PublicationStatus;
  scheduled_for: string;
  published_at: string | null;
  title: string;
  description: string;
  privacy: PostPrivacy;
  made_for_kids: boolean;
  external_post_id: string | null;
  url: string | null;
  error: string | null;
  job_id: string | null;
  metadata: Record<string, unknown>;
  created_at: string;
  updated_at: string;
  content_title: string | null;
  job: JobBrief | null;
}

export interface PublicationScheduleResponse {
  publication: Publication;
  job: Job;
}

export interface PublicationListResponse {
  items: Publication[];
  total: number;
}

export interface Comment {
  id: string;
  user_id: string;
  content_item_id: string | null;
  publication_id: string | null;
  platform: PublishPlatform;
  platform_comment_id: string;
  platform_parent_id: string | null;
  author_name: string | null;
  author_channel_id: string | null;
  text: string;
  like_count: number | null;
  published_at: string | null;
  status: CommentStatus;
  reply_text: string | null;
  replied_at: string | null;
  metadata: Record<string, unknown>;
  created_at: string;
  updated_at: string;
  content_title: string | null;
}

export interface CommentListResponse {
  items: Comment[];
  total: number;
}

export interface CommentSyncResponse {
  job: Job;
  publications: number;
}

export interface InsightsSummary {
  content_items: number;
  published_posts: number;
  tracked_posts: number;
  snapshots: number;
  total_views: number;
  total_likes: number;
  total_comments: number;
  total_shares: number;
  total_saves: number;
  engagement_rate: number | null;
}

export interface PlatformInsight {
  platform: string;
  posts: number;
  views: number;
  likes: number;
  comments: number;
  shares: number;
  saves: number;
  engagement_rate: number | null;
  last_captured_at: string | null;
}

export interface TopContentInsight {
  content_item_id: string;
  title: string;
  platform: string;
  url: string | null;
  views: number;
  likes: number;
  comments: number;
  shares: number;
  saves: number;
  engagement_rate: number | null;
  captured_at: string | null;
  published_at: string | null;
  hook: string | null;
  template_name: string | null;
}

export interface TemplateInsight {
  blueprint_id: string | null;
  name: string;
  posts: number;
  views: number;
  engagement_rate: number | null;
}

export interface HookInsight {
  hook: string;
  content_item_id: string;
  title: string;
  platform: string;
  views: number;
  engagement_rate: number | null;
}

export interface ResearchVideoInsight {
  id: string;
  title: string | null;
  creator: string | null;
  views: number | null;
  outlier_score: number | null;
  url: string | null;
}

export interface ResearchInsight {
  creators: number;
  videos: number;
  outliers: number;
  top_videos: ResearchVideoInsight[];
}

export interface InsightsResponse {
  summary: InsightsSummary;
  platforms: PlatformInsight[];
  top_content: TopContentInsight[];
  top_templates: TemplateInsight[];
  top_hooks: HookInsight[];
  research: ResearchInsight;
  generated_at: string;
}

export interface InsightsState {
  insights: InsightsResponse;
  publications: Publication[];
  comments: Comment[];
}
