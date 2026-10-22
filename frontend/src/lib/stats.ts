import type { Campaign, Clip, Video } from "../types";

export interface ClipWithContext {
  clip: Clip;
  video: Video;
  campaign: Campaign;
}

export function campaignClips(campaign: Campaign): Clip[] {
  return campaign.videos.flatMap((video) => video.clips);
}

export function campaignStats(campaign: Campaign) {
  const clips = campaignClips(campaign);
  const scheduled = clips
    .filter((clip) => clip.status === "scheduled" && clip.scheduled_at)
    .sort((a, b) => (a.scheduled_at! < b.scheduled_at! ? -1 : 1));
  return {
    videos: campaign.videos.length,
    clips: clips.length,
    pending: clips.filter((clip) => clip.status === "rendered").length,
    scheduled: clips.filter((clip) => clip.status === "scheduled").length,
    uploaded: clips.filter((clip) => clip.status === "uploaded").length,
    rejected: clips.filter((clip) => clip.status === "rejected").length,
    failed: clips.filter(
      (clip) => clip.status === "render_failed" || clip.status === "upload_failed",
    ).length,
    nextUpload: scheduled[0] ?? null,
  };
}

export function flattenClips(campaigns: Campaign[]): ClipWithContext[] {
  return campaigns.flatMap((campaign) =>
    campaign.videos.flatMap((video) =>
      video.clips.map((clip) => ({ clip, video, campaign })),
    ),
  );
}

export function upcomingUploads(
  campaigns: Campaign[],
  limit?: number,
): ClipWithContext[] {
  const items = flattenClips(campaigns)
    .filter(
      (item) =>
        (item.clip.status === "scheduled" || item.clip.status === "uploading") &&
        item.clip.scheduled_at,
    )
    .sort((a, b) => (a.clip.scheduled_at! < b.clip.scheduled_at! ? -1 : 1));
  return typeof limit === "number" ? items.slice(0, limit) : items;
}

export function recentUploads(campaigns: Campaign[]): ClipWithContext[] {
  return flattenClips(campaigns)
    .filter((item) => item.clip.status === "uploaded" && item.clip.uploaded_at)
    .sort((a, b) => (a.clip.uploaded_at! < b.clip.uploaded_at! ? 1 : -1));
}

export function globalStats(campaigns: Campaign[]) {
  const clips = flattenClips(campaigns).map((item) => item.clip);
  const weekAgo = Date.now() - 7 * 24 * 3600_000;
  return {
    activeCampaigns: campaigns.filter((campaign) => campaign.status === "active").length,
    totalCampaigns: campaigns.length,
    pendingReview: clips.filter((clip) => clip.status === "rendered").length,
    scheduled: clips.filter((clip) => clip.status === "scheduled").length,
    uploadedWeek: clips.filter(
      (clip) =>
        clip.status === "uploaded" &&
        clip.uploaded_at !== null &&
        new Date(clip.uploaded_at).getTime() >= weekAgo,
    ).length,
    totalClips: clips.length,
  };
}
