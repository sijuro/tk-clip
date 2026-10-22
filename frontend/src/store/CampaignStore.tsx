import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import type { Campaign, CampaignRules, Clip, NewCampaignInput } from "../types";
import { api } from "../lib/api";

const POLL_MS = 4000;

interface CampaignContextValue {
  campaigns: Campaign[];
  loading: boolean;
  error: string | null;
  connected: boolean;
  refresh: () => Promise<void>;
  clearError: () => void;
  addCampaign: (input: NewCampaignInput) => Promise<Campaign>;
  updateRules: (campaignId: string, rules: CampaignRules) => Promise<void>;
  toggleStatus: (campaignId: string) => Promise<void>;
  addVideos: (campaignId: string, urls: string[], caption: string) => Promise<void>;
  approveClip: (clipId: string) => Promise<void>;
  uploadClipNow: (clipId: string) => Promise<void>;
  rejectClip: (clipId: string) => Promise<void>;
  restoreClip: (clipId: string) => Promise<void>;
  rescheduleClip: (clipId: string, isoDate: string) => Promise<void>;
  retryVideo: (videoId: string) => Promise<void>;
  processQueue: (videoId?: string) => Promise<void>;
}

const CampaignContext = createContext<CampaignContextValue | null>(null);

function messageOf(error: unknown): string {
  return error instanceof Error ? error.message : "Error inesperado";
}

function replaceCampaign(list: Campaign[], updated: Campaign): Campaign[] {
  return list.map((campaign) => (campaign.id === updated.id ? updated : campaign));
}

function replaceClip(list: Campaign[], clip: Clip): Campaign[] {
  return list.map((campaign) => {
    let changed = false;
    const videos = campaign.videos.map((video) => {
      if (video.id !== clip.video_id) return video;
      changed = true;
      return {
        ...video,
        clips: video.clips.map((item) => (item.id === clip.id ? clip : item)),
      };
    });
    if (!changed) return campaign;
    return { ...campaign, videos, updated_at: new Date().toISOString() };
  });
}

export function CampaignProvider({ children }: { children: ReactNode }) {
  const [campaigns, setCampaigns] = useState<Campaign[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [connected, setConnected] = useState(false);
  const inFlight = useRef(false);

  const refresh = useCallback(async () => {
    if (inFlight.current) return;
    inFlight.current = true;
    try {
      const data = await api.listCampaigns();
      setCampaigns(data);
      setConnected(true);
      setError(null);
    } catch (reason) {
      setConnected(false);
      setError(messageOf(reason));
    } finally {
      inFlight.current = false;
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refresh();
    const timer = window.setInterval(() => {
      void refresh();
    }, POLL_MS);
    return () => window.clearInterval(timer);
  }, [refresh]);

  useEffect(() => {
    const onFocus = () => void refresh();
    const onVisibility = () => {
      if (!document.hidden) void refresh();
    };
    window.addEventListener("focus", onFocus);
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      window.removeEventListener("focus", onFocus);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [refresh]);

  const clearError = useCallback(() => setError(null), []);

  const addCampaign = useCallback(
    async (input: NewCampaignInput): Promise<Campaign> => {
      try {
        const campaign = await api.createCampaign(input);
        setCampaigns((previous) => [
          campaign,
          ...previous.filter((item) => item.id !== campaign.id),
        ]);
        void refresh();
        return campaign;
      } catch (reason) {
        setError(messageOf(reason));
        throw reason;
      }
    },
    [refresh],
  );

  const updateRules = useCallback(
    async (campaignId: string, rules: CampaignRules) => {
      try {
        const campaign = await api.updateCampaign(campaignId, { rules });
        setCampaigns((previous) => replaceCampaign(previous, campaign));
        void refresh();
      } catch (reason) {
        setError(messageOf(reason));
        throw reason;
      }
    },
    [refresh],
  );

  const toggleStatus = useCallback(
    async (campaignId: string) => {
      const current = campaigns.find((campaign) => campaign.id === campaignId);
      if (!current) return;
      const nextStatus = current.status === "active" ? "paused" : "active";
      try {
        const campaign = await api.updateCampaign(campaignId, {
          status: nextStatus,
        });
        setCampaigns((previous) => replaceCampaign(previous, campaign));
        void refresh();
      } catch (reason) {
        setError(messageOf(reason));
      }
    },
    [campaigns, refresh],
  );

  const addVideos = useCallback(
    async (campaignId: string, urls: string[], caption: string) => {
      try {
        const campaign = await api.addVideos(campaignId, urls, caption);
        setCampaigns((previous) => replaceCampaign(previous, campaign));
        void refresh();
      } catch (reason) {
        setError(messageOf(reason));
      }
    },
    [refresh],
  );

  const approveClip = useCallback(
    async (clipId: string) => {
      try {
        const clip = await api.approveClip(clipId);
        setCampaigns((previous) => replaceClip(previous, clip));
        void refresh();
      } catch (reason) {
        setError(messageOf(reason));
      }
    },
    [refresh],
  );

  const uploadClipNow = useCallback(
    async (clipId: string) => {
      try {
        const clip = await api.uploadClipNow(clipId);
        setCampaigns((previous) => replaceClip(previous, clip));
        void refresh();
      } catch (reason) {
        setError(messageOf(reason));
      }
    },
    [refresh],
  );

  const rejectClip = useCallback(
    async (clipId: string) => {
      try {
        const clip = await api.rejectClip(clipId);
        setCampaigns((previous) => replaceClip(previous, clip));
        void refresh();
      } catch (reason) {
        setError(messageOf(reason));
      }
    },
    [refresh],
  );

  const restoreClip = useCallback(
    async (clipId: string) => {
      try {
        const clip = await api.restoreClip(clipId);
        setCampaigns((previous) => replaceClip(previous, clip));
        void refresh();
      } catch (reason) {
        setError(messageOf(reason));
      }
    },
    [refresh],
  );

  const rescheduleClip = useCallback(
    async (clipId: string, isoDate: string) => {
      try {
        const clip = await api.rescheduleClip(clipId, isoDate);
        setCampaigns((previous) => replaceClip(previous, clip));
        void refresh();
      } catch (reason) {
        setError(messageOf(reason));
      }
    },
    [refresh],
  );

  const retryVideo = useCallback(
    async (videoId: string) => {
      try {
        await api.retryVideo(videoId);
        void refresh();
      } catch (reason) {
        setError(messageOf(reason));
      }
    },
    [refresh],
  );

  const processQueue = useCallback(
    async (videoId?: string) => {
      try {
        await api.processQueue(videoId);
        void refresh();
      } catch (reason) {
        setError(messageOf(reason));
      }
    },
    [refresh],
  );

  const value = useMemo<CampaignContextValue>(
    () => ({
      campaigns,
      loading,
      error,
      connected,
      refresh,
      clearError,
      addCampaign,
      updateRules,
      toggleStatus,
      addVideos,
      approveClip,
      uploadClipNow,
      rejectClip,
      restoreClip,
      rescheduleClip,
      retryVideo,
      processQueue,
    }),
    [
      campaigns,
      loading,
      error,
      connected,
      refresh,
      clearError,
      addCampaign,
      updateRules,
      toggleStatus,
      addVideos,
      approveClip,
      uploadClipNow,
      rejectClip,
      restoreClip,
      rescheduleClip,
      retryVideo,
      processQueue,
    ],
  );

  return <CampaignContext.Provider value={value}>{children}</CampaignContext.Provider>;
}

export function useCampaigns(): CampaignContextValue {
  const context = useContext(CampaignContext);
  if (!context) {
    throw new Error("useCampaigns debe usarse dentro de CampaignProvider");
  }
  return context;
}
