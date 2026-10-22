import {
  CalendarClock,
  Check,
  Globe2,
  RotateCcw,
  Rocket,
  Send,
  Timer,
  X,
} from "lucide-react";
import { useEffect, useState } from "react";
import type { Campaign, Clip, Video } from "../types";
import {
  formatClipRange,
  formatDateTime,
  formatDuration,
  fromDatetimeLocal,
  toDatetimeLocal,
} from "../lib/format";
import { Modal, ModalClose, StatusBadge } from "./ui";

export function ClipModal({
  clip,
  campaign,
  video,
  onClose,
  onApprove,
  onUploadNow,
  onReject,
  onRestore,
  onReschedule,
}: {
  clip: Clip | null;
  campaign: Campaign;
  video: Video | null;
  onClose: () => void;
  onApprove: () => void;
  onUploadNow: () => void;
  onReject: () => void;
  onRestore: () => void;
  onReschedule: (isoDate: string) => void;
}) {
  const [date, setDate] = useState("");

  useEffect(() => {
    setDate(toDatetimeLocal(clip?.scheduled_at ?? null));
  }, [clip?.id, clip?.scheduled_at]);

  if (!clip) return null;

  const canReview = clip.status === "rendered" && Boolean(clip.path);
  const hasFile = Boolean(clip.path);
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
  const isScheduled = clip.status === "scheduled";

  return (
    <Modal open onClose={onClose} labelledBy="clip-modal-title">
      <div className="sticky top-0 z-10 flex items-center justify-between gap-3 border-b border-white/[0.07] bg-ink-900/95 px-4 py-3 backdrop-blur sm:px-5">
        <div className="min-w-0">
          <p className="text-[10px] font-semibold uppercase tracking-[0.16em] text-accent-300/80">
            Detalle del clip
          </p>
          <p className="truncate text-sm font-medium text-slate-200">{campaign.name}</p>
        </div>
        <ModalClose onClose={onClose} />
      </div>

      <div className="p-4 sm:p-5">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <StatusBadge status={clip.status} kind="clip" />
          </div>
          <h2
            id="clip-modal-title"
            className="text-lg font-semibold tracking-tight text-white"
          >
            {clip.sign || "Clip sin cartel"}
          </h2>
          <p className="mt-1 line-clamp-2 text-xs text-slate-500">
            {video?.title ?? "Vídeo"}
          </p>

          <dl className="mt-4 grid grid-cols-2 gap-3 text-xs">
            <div className="rounded-xl border border-white/[0.06] bg-white/[0.02] p-3">
              <dt className="flex items-center gap-1 text-slate-500">
                <Timer className="h-3 w-3" aria-hidden />
                Duración
              </dt>
              <dd className="mt-1 font-medium text-slate-200">
                {formatDuration(clip.duration)}
              </dd>
            </div>
            <div className="rounded-xl border border-white/[0.06] bg-white/[0.02] p-3">
              <dt className="flex items-center gap-1 text-slate-500">
                <CalendarClock className="h-3 w-3" aria-hidden />
                {isUploaded ? "Subido" : "Programado"}
              </dt>
              <dd className="mt-1 font-medium text-slate-200">
                {isUploaded
                  ? formatDateTime(clip.uploaded_at, campaign.rules.timezone)
                  : clip.scheduled_at
                    ? formatDateTime(clip.scheduled_at, campaign.rules.timezone)
                    : "—"}
              </dd>
            </div>
            <div className="rounded-xl border border-white/[0.06] bg-white/[0.02] p-3">
              <dt className="text-slate-500">Rango en el vídeo</dt>
              <dd className="mt-1 font-medium tabular-nums text-slate-200">
                {formatClipRange(clip.start, clip.end)}
              </dd>
            </div>
            <div className="rounded-xl border border-white/[0.06] bg-white/[0.02] p-3">
              <dt className="text-slate-500">Decisión</dt>
              <dd className="mt-1 flex items-center gap-1.5 font-medium text-slate-200">
                {clip.decided_via === "telegram" ? (
                  <>
                    <Send className="h-3 w-3 text-sky-300" aria-hidden />
                    Telegram
                  </>
                ) : clip.decided_via === "web" ? (
                  <>
                    <Globe2 className="h-3 w-3 text-accent-300" aria-hidden />
                    Web
                  </>
                ) : (
                  "Pendiente"
                )}
              </dd>
            </div>
          </dl>

          {clip.error ? (
            <div className="mt-3 rounded-xl border border-rose-400/15 bg-rose-400/[0.06] p-3 text-xs text-rose-200/80">
              {clip.error}
            </div>
          ) : null}

          <div className="mt-3 rounded-xl border border-white/[0.06] bg-white/[0.02] p-3">
            <p className="text-[10px] uppercase tracking-wider text-slate-500">
              Título en TikTok
            </p>
            <p className="mt-1 text-[11px] leading-relaxed text-slate-300">
              {clip.caption || "—"}
            </p>
            {campaign.rules.mode === "inbox" ? (
              <p className="mt-1.5 text-[10px] leading-relaxed text-slate-600">
                En modo bandeja TikTok no acepta el título por API: cópialo aquí
                o desde el mensaje de Telegram al publicar el borrador.
              </p>
            ) : null}
          </div>

          {isScheduled ? (
            <div className="mt-4 rounded-xl border border-white/[0.07] bg-ink-950/40 p-3">
              <label className="label" htmlFor="clip-date">
                Cambiar hora de subida
              </label>
              <div className="mt-2 flex flex-col gap-2 sm:flex-row">
                <input
                  id="clip-date"
                  type="datetime-local"
                  value={date}
                  onChange={(event) => setDate(event.target.value)}
                  className="input"
                />
                <button
                  type="button"
                  disabled={!date}
                  onClick={() => {
                    if (date) onReschedule(fromDatetimeLocal(date));
                  }}
                  className="btn-primary shrink-0"
                >
                  <CalendarClock className="h-4 w-4" aria-hidden />
                  Guardar hora
                </button>
              </div>
              <p className="mt-1.5 text-[10px] text-slate-600">
                Zona horaria de la campaña: {campaign.rules.timezone}. La web y el
                botón “Cambiar hora” de Telegram modifican la misma hora.
              </p>
            </div>
          ) : null}

          <div className="mt-4 flex flex-wrap gap-2">
            {canReview ? (
              <>
                <button type="button" onClick={onApprove} className="btn-success">
                  <Check className="h-4 w-4" aria-hidden />
                  Aprobar y programar
                </button>
                <button type="button" onClick={onReject} className="btn-ghost">
                  <X className="h-4 w-4" aria-hidden />
                  Rechazar
                </button>
              </>
            ) : null}

            {isScheduled ? (
              <button type="button" onClick={onReject} className="btn-ghost">
                <X className="h-4 w-4" aria-hidden />
                Quitar de la agenda
              </button>
            ) : null}

            {canRestore ? (
              <button type="button" onClick={onRestore} className="btn-ghost">
                <RotateCcw className="h-4 w-4" aria-hidden />
                Devolver a revisión
              </button>
            ) : null}

            {canUploadNow ? (
              <button
                type="button"
                onClick={onUploadNow}
                title="Sube el clip ahora, sin esperar la hora programada"
                className="btn-primary"
              >
                <Rocket className="h-4 w-4" aria-hidden />
                Subir ahora
              </button>
            ) : null}

            {isUploaded ? (
              <p className="flex items-center gap-2 rounded-xl border border-emerald-400/15 bg-emerald-400/[0.06] px-3 py-2 text-xs text-emerald-300">
                <Check className="h-4 w-4" aria-hidden />
                Ya está en la bandeja de TikTok.
              </p>
            ) : null}
          </div>
        </div>
      </div>
    </Modal>
  );
}
