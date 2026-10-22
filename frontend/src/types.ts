export type CampaignStatus = "active" | "paused" | "draft" | "archived";

export type VideoStatus =
  | "queued"
  | "downloading"
  | "transcribing"
  | "planning"
  | "rendering"
  | "rendered"
  | "failed";

export type ClipStatus =
  | "rendered"
  | "approved"
  | "scheduled"
  | "uploading"
  | "uploaded"
  | "rejected"
  | "blocked"
  | "render_failed"
  | "upload_failed";

export type DecisionChannel = "web" | "telegram";

export interface CampaignRules {
  clip_min_seconds: number;
  clip_max_seconds: number;
  minutes_per_cut: number;
  extra_rules: string;
  mentions: string;
  hashtags: string;
  language: string | null;
  mode: "inbox" | "direct";
  upload_interval_hours: number;
  upload_window_start: string;
  upload_window_end: string;
  max_uploads_24h: number;
  first_upload_at: string | null;
  timezone: string;
  notify_telegram: boolean;
}

export interface Clip {
  id: string;
  video_id: string;
  path: string | null;
  sign: string | null;
  start: number;
  end: number;
  duration: number;
  status: ClipStatus;
  scheduled_at: string | null;
  caption: string;
  error: string | null;
  created_at: string;
  uploaded_at: string | null;
  decided_at: string | null;
  decided_via: DecisionChannel | null;
  telegram_message_id: string | null;
}

export interface Video {
  id: string;
  campaign_id: string;
  url: string;
  title: string;
  caption: string;
  status: VideoStatus;
  flow_run_id: string | null;
  error: string | null;
  created_at: string;
  clips: Clip[];
}

export interface Campaign {
  id: string;
  name: string;
  status: CampaignStatus;
  rules: CampaignRules;
  videos: Video[];
  created_at: string;
  updated_at: string;
}

export interface NewCampaignInput {
  name: string;
  rules: CampaignRules;
  urls: string[];
}
