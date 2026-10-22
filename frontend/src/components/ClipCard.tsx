import {
  CalendarClock,
  Check,
  Globe2,
  RotateCcw,
  Rocket,
  Send,
  X,
} from "lucide-react";
import type { Campaign, Clip } from "../types";
import { formatDateTime, formatDuration } from "../lib/format";
import { clipStatusMeta } from "../lib/status";
import { StatusBadge } from "./ui";

export function ClipCard({
  clip,
  campaign,
  onOpen,
  onApprove,
  onUploadNow,
  onReject,
  onRestore,
}: {
  clip: Clip;
  campaign: Campaign;
  onOpen: () => void;
  onApprove: () => void;
  onUploadNow: () => void;
  onReject: () => void;
  onRestore: () => void;
}) {
  const hasFile = Boolean(clip.path);
  const canReview = clip.status === "rendered" && hasFile;
  const canRestore =
    clip.status === "render_failed" ||
    (hasFile &&
      (clip.status === "rejected" ||
        clip.status === "blocked" ||
        clip.status === "upload_failed"));
  const canUploadNow =
    hasFile &&
    (clip.status === "rendered" ||
      clip.status === "approved" ||
      clip.status === "scheduled" ||
      clip.status === "blocked" ||
      clip.status === "upload_failed");
  const isUploaded = clip.status === "uploaded";

  return (
    <article className="group overflow-hidden rounded-2xl border border-white/[0.07] bg-ink-900/70 p-3.5 transition hover:border-accent-400/25">
      <button
        type="button"
        onClick={onOpen}
        className="block w-full text-left focus:outline-none focus-visible:ring-2 focus-visible:ring-accent-400/60"
        aria-label={`Abrir clip ${clip.sign ?? ""}`}
      >
        <div className="flex items-start justify-between gap-2">
          <StatusBadge status={clip.status} kind="clip" />
          <span className="shrink-0 rounded-md bg-white/[0.04] px-1.5 py-0.5 text-[10px] font-medium tabular-nums text-slate-400">
            {formatDuration(clip.duration)}
          </span>
        </div>
        <p className="mt-2 line-clamp-2 text-sm font-semibold leading-snug text-slate-100">
          {clip.sign || "Clip sin cartel"}
        </p>
        <p className="mt-1 text-[11px] tabular-nums text-slate-500">
          {formatDuration(clip.start)} → {formatDuration(clip.end)}
        </p>
      </button>

      <div className="mt-3 space-y-2.5 border-t border-white/[0.06] pt-3">
        <div className="flex items-center justify-between gap-2">
          {clip.scheduled_at ? (
            <p className="flex min-w-0 items-center gap-1 truncate text-[11px] text-slate-400">
              <CalendarClock className="h-3 w-3 shrink-0" aria-hidden />
              {formatDateTime(clip.scheduled_at, campaign.rules.timezone)}
            </p>
          ) : (
            <p className="text-[11px] text-slate-500">
              {clipStatusMeta[clip.status].label}
            </p>
          )}
          {clip.decided_via ? (
            <span className="flex shrink-0 items-center gap-1 text-[10px] text-slate-500">
              {clip.decided_via === "telegram" ? (
                <Send className="h-3 w-3" aria-hidden />
              ) : (
                <Globe2 className="h-3 w-3" aria-hidden />
              )}
              {clip.decided_via === "telegram" ? "Telegram" : "Web"}
            </span>
          ) : null}
        </div>

        {canReview ? (
          <div className="grid grid-cols-2 gap-1.5">
            <button type="button" onClick={onApprove} className="btn-success !px-2 !py-2 text-xs">
              <Check className="h-3.5 w-3.5" aria-hidden />
              Aprobar
            </button>
            <button type="button" onClick={onReject} className="btn-ghost !px-2 !py-2 text-xs">
              <X className="h-3.5 w-3.5" aria-hidden />
              Rechazar
            </button>
          </div>
        ) : clip.status === "scheduled" ? (
          <div className="grid grid-cols-2 gap-1.5">
            <button type="button" onClick={onOpen} className="btn-ghost !px-2 !py-2 text-xs">
              <CalendarClock className="h-3.5 w-3.5" aria-hidden />
              Cambiar hora
            </button>
            <button type="button" onClick={onReject} className="btn-ghost !px-2 !py-2 text-xs">
              <X className="h-3.5 w-3.5" aria-hidden />
              Quitar
            </button>
          </div>
        ) : canRestore ? (
          <button type="button" onClick={onRestore} className="btn-ghost w-full !px-2 !py-2 text-xs">
            <RotateCcw className="h-3.5 w-3.5" aria-hidden />
            Devolver a revisión
          </button>
        ) : isUploaded ? (
          <p className="flex items-center justify-center gap-1.5 rounded-lg bg-emerald-400/[0.08] py-2 text-xs font-medium text-emerald-300">
            <Check className="h-3.5 w-3.5" aria-hidden />
            Subido a TikTok
          </p>
        ) : null}

        {canUploadNow ? (
          <button
            type="button"
            onClick={onUploadNow}
            title="Sube el clip ahora, sin esperar la hora programada"
            className="btn-primary w-full !px-2 !py-2 text-xs"
          >
            <Rocket className="h-3.5 w-3.5" aria-hidden />
            Subir ahora
          </button>
        ) : null}
      </div>
    </article>
  );
}
