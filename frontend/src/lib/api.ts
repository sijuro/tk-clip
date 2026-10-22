import type { Campaign, CampaignRules, Clip, NewCampaignInput, Video } from "../types";

const API_BASE = "/api";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers ?? {}),
    },
  });

  if (!response.ok) {
    let detail = `${response.status} ${response.statusText}`;
    try {
      const payload = (await response.json()) as { detail?: unknown };
      if (payload?.detail) {
        detail =
          typeof payload.detail === "string"
            ? payload.detail
            : JSON.stringify(payload.detail);
      }
    } catch {
      // La respuesta no era JSON; nos quedamos con el status.
    }
    throw new Error(detail);
  }

  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

export const api = {
  listCampaigns: () => request<Campaign[]>("/campaigns"),

  createCampaign: (input: NewCampaignInput) =>
    request<Campaign>("/campaigns", {
      method: "POST",
      body: JSON.stringify(input),
    }),

  getCampaign: (campaignId: string) =>
    request<Campaign>(`/campaigns/${campaignId}`),

  updateCampaign: (
    campaignId: string,
    patch: {
      name?: string;
      status?: Campaign["status"];
      rules?: CampaignRules;
    },
  ) =>
    request<Campaign>(`/campaigns/${campaignId}`, {
      method: "PATCH",
      body: JSON.stringify(patch),
    }),

  addVideos: (campaignId: string, urls: string[], caption: string) =>
    request<Campaign>(`/campaigns/${campaignId}/videos`, {
      method: "POST",
      body: JSON.stringify({ urls, caption }),
    }),

  retryVideo: (videoId: string) =>
    request<Video>(`/videos/${videoId}/retry`, { method: "POST" }),

  processQueue: (videoId?: string) =>
    request<Video>("/queue/process", {
      method: "POST",
      body: JSON.stringify(videoId ? { video_id: videoId } : {}),
    }),

  approveClip: (clipId: string) =>
    request<Clip>(`/clips/${clipId}/approve`, { method: "POST" }),

  uploadClipNow: (clipId: string) =>
    request<Clip>(`/clips/${clipId}/upload-now`, { method: "POST" }),

  rejectClip: (clipId: string) =>
    request<Clip>(`/clips/${clipId}/reject`, { method: "POST" }),

  restoreClip: (clipId: string) =>
    request<Clip>(`/clips/${clipId}/restore`, { method: "POST" }),

  rescheduleClip: (clipId: string, scheduledAt: string) =>
    request<Clip>(`/clips/${clipId}/reschedule`, {
      method: "POST",
      body: JSON.stringify({ scheduled_at: scheduledAt }),
    }),
};
