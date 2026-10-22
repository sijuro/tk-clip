import type { CampaignRules } from "../types";

export const defaultRules: CampaignRules = {
  clip_min_seconds: 30,
  clip_max_seconds: 60,
  minutes_per_cut: 5,
  extra_rules: "",
  mentions: "",
  hashtags: "",
  language: "es",
  mode: "inbox",
  upload_interval_hours: 8,
  upload_window_start: "09:00",
  upload_window_end: "23:00",
  max_uploads_24h: 5,
  first_upload_at: null,
  timezone: "Europe/Madrid",
  notify_telegram: true,
};
