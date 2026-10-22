import type { CampaignStatus, ClipStatus, VideoStatus } from "../types";

export interface StatusMeta {
  label: string;
  className: string;
  dot: string;
}

export const campaignStatusMeta: Record<CampaignStatus, StatusMeta> = {
  active: {
    label: "Activa",
    className: "border-emerald-400/20 bg-emerald-400/10 text-emerald-300",
    dot: "bg-emerald-400",
  },
  paused: {
    label: "Pausada",
    className: "border-amber-400/20 bg-amber-400/10 text-amber-300",
    dot: "bg-amber-400",
  },
  draft: {
    label: "Borrador",
    className: "border-slate-400/20 bg-slate-400/10 text-slate-300",
    dot: "bg-slate-400",
  },
  archived: {
    label: "Archivada",
    className: "border-slate-500/20 bg-slate-500/10 text-slate-400",
    dot: "bg-slate-500",
  },
};

export const videoStatusMeta: Record<VideoStatus, StatusMeta> = {
  queued: {
    label: "En cola",
    className: "border-slate-400/20 bg-slate-400/10 text-slate-300",
    dot: "bg-slate-400",
  },
  downloading: {
    label: "Descargando",
    className: "border-sky-400/20 bg-sky-400/10 text-sky-300",
    dot: "bg-sky-400",
  },
  transcribing: {
    label: "Transcribiendo",
    className: "border-cyan-400/20 bg-cyan-400/10 text-cyan-300",
    dot: "bg-cyan-400",
  },
  planning: {
    label: "Planificando",
    className: "border-indigo-400/20 bg-indigo-400/10 text-indigo-300",
    dot: "bg-indigo-400",
  },
  rendering: {
    label: "Renderizando",
    className: "border-violet-400/20 bg-violet-400/10 text-violet-300",
    dot: "bg-violet-400",
  },
  rendered: {
    label: "Renderizado",
    className: "border-emerald-400/20 bg-emerald-400/10 text-emerald-300",
    dot: "bg-emerald-400",
  },
  failed: {
    label: "Fallido",
    className: "border-rose-400/20 bg-rose-400/10 text-rose-300",
    dot: "bg-rose-400",
  },
};

export const clipStatusMeta: Record<ClipStatus, StatusMeta> = {
  rendered: {
    label: "Por revisar",
    className: "border-amber-400/20 bg-amber-400/10 text-amber-300",
    dot: "bg-amber-400",
  },
  approved: {
    label: "Aprobado",
    className: "border-emerald-400/20 bg-emerald-400/10 text-emerald-300",
    dot: "bg-emerald-400",
  },
  scheduled: {
    label: "Programado",
    className: "border-violet-400/20 bg-violet-400/10 text-violet-300",
    dot: "bg-violet-400",
  },
  uploading: {
    label: "Subiendo",
    className: "border-sky-400/20 bg-sky-400/10 text-sky-300",
    dot: "bg-sky-400",
  },
  uploaded: {
    label: "Subido",
    className: "border-emerald-400/20 bg-emerald-400/10 text-emerald-300",
    dot: "bg-emerald-400",
  },
  rejected: {
    label: "Rechazado",
    className: "border-slate-500/20 bg-slate-500/10 text-slate-400",
    dot: "bg-slate-500",
  },
  blocked: {
    label: "Bloqueado",
    className: "border-amber-400/20 bg-amber-400/10 text-amber-300",
    dot: "bg-amber-400",
  },
  render_failed: {
    label: "Falló el render",
    className: "border-rose-400/20 bg-rose-400/10 text-rose-300",
    dot: "bg-rose-400",
  },
  upload_failed: {
    label: "Falló la subida",
    className: "border-rose-400/20 bg-rose-400/10 text-rose-300",
    dot: "bg-rose-400",
  },
};

export const videoSteps: Array<{ key: VideoStatus; short: string }> = [
  { key: "downloading", short: "Descarga" },
  { key: "transcribing", short: "Transcripción" },
  { key: "planning", short: "Cortes" },
  { key: "rendering", short: "Render" },
  { key: "rendered", short: "Listo" },
];

export function videoStepIndex(status: VideoStatus): number {
  const index = videoSteps.findIndex((step) => step.key === status);
  if (status === "queued") return -1;
  if (status === "failed") return -1;
  return index;
}
