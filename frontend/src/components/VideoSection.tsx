import { useState } from "react";
import {
  AlertTriangle,
  ChevronDown,
  Clapperboard,
  ExternalLink,
  Loader2,
  Play,
  RefreshCw,
  Send,
} from "lucide-react";
import type { Campaign, Clip, Video } from "../types";
import { formatDateTime, formatRelative, hostname } from "../lib/format";
import { videoStepIndex, videoSteps } from "../lib/status";
import { StatusBadge } from "./ui";
import { ClipCard } from "./ClipCard";

function ClipSkeleton() {
  return (
    <div className="overflow-hidden rounded-2xl border border-white/[0.06] bg-ink-900/60">
      <div className="aspect-[9/16] animate-pulse bg-gradient-to-br from-white/[0.06] to-white/[0.02]" />
      <div className="space-y-2 p-3">
        <div className="h-3 w-3/4 animate-pulse rounded bg-white/[0.06]" />
        <div className="h-7 animate-pulse rounded-lg bg-white/[0.04]" />
      </div>
    </div>
  );
}

export function VideoSection({
  campaign,
  video,
  defaultOpen = false,
  onApprove,
  onUploadNow,
  onReject,
  onRestore,
  onOpenClip,
  onRetry,
  onProcess,
}: {
  campaign: Campaign;
  video: Video;
  defaultOpen?: boolean;
  onApprove: (clip: Clip) => void;
  onUploadNow: (clip: Clip) => void;
  onReject: (clip: Clip) => void;
  onRestore: (clip: Clip) => void;
  onOpenClip: (clip: Clip) => void;
  onRetry: () => void;
  onProcess: () => void;
}) {
  const [open, setOpen] = useState(defaultOpen);
  const stepIndex = videoStepIndex(video.status);
  const isFailed = video.status === "failed";
  const isRendering = video.status === "rendering";
  const isQueued = video.status === "queued";
  const pending = video.clips.filter((clip) => clip.status === "rendered").length;
  const telegramDecisions = video.clips.filter(
    (clip) => clip.decided_via === "telegram",
  ).length;

  return (
    <section className="card overflow-hidden">
      <button
        type="button"
        onClick={() => setOpen((value) => !value)}
        className="flex w-full items-start gap-3 p-4 text-left transition hover:bg-white/[0.02] sm:p-5"
        aria-expanded={open}
      >
        <span
          className={`mt-0.5 grid h-9 w-9 shrink-0 place-items-center rounded-xl border ${
            isFailed
              ? "border-rose-400/20 bg-rose-400/10 text-rose-300"
              : "border-white/10 bg-white/[0.04] text-slate-400"
          }`}
        >
          {isRendering ? (
            <Loader2 className="h-4 w-4 animate-spin" aria-hidden />
          ) : isFailed ? (
            <AlertTriangle className="h-4 w-4" aria-hidden />
          ) : (
            <Clapperboard className="h-4 w-4" aria-hidden />
          )}
        </span>

        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <StatusBadge status={video.status} kind="video" />
            {pending > 0 ? (
              <span className="pill border-amber-400/20 bg-amber-400/10 text-amber-300">
                {pending} por revisar
              </span>
            ) : null}
            {telegramDecisions > 0 ? (
              <span className="pill border-sky-400/20 bg-sky-400/10 text-sky-300">
                <Send className="h-3 w-3" aria-hidden />
                {telegramDecisions} desde Telegram
              </span>
            ) : null}
          </div>
          <h3 className="mt-2 line-clamp-2 text-sm font-semibold text-slate-100 sm:text-base">
            {video.title}
          </h3>
          <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-slate-500">
            <span className="inline-flex items-center gap-1">
              <ExternalLink className="h-3 w-3" aria-hidden />
              {hostname(video.url)}
            </span>
            <span>{formatRelative(video.created_at)}</span>
            <span>
              {video.clips.length} clip{video.clips.length === 1 ? "" : "s"}
            </span>
            {video.flow_run_id ? (
              <span className="font-mono text-[10px] text-slate-600">
                {video.flow_run_id}
              </span>
            ) : null}
          </div>
        </div>

        <ChevronDown
          className={`mt-1 h-4 w-4 shrink-0 text-slate-500 transition ${
            open ? "rotate-180" : ""
          }`}
          aria-hidden
        />
      </button>

      {open ? (
        <div className="border-t border-white/[0.06] px-4 pb-4 pt-4 sm:px-5 sm:pb-5">
          <div className="mb-4 flex items-center gap-1 overflow-x-auto no-scrollbar">
            {videoSteps.map((step, index) => {
              const done = stepIndex >= 0 && index < stepIndex;
              const current = stepIndex === index;
              return (
                <div key={step.key} className="flex min-w-0 flex-1 items-center gap-1">
                  <div className="flex min-w-0 flex-col items-center gap-1">
                    <span
                      className={`h-1.5 w-full min-w-6 rounded-full ${
                        isFailed
                          ? index <= Math.max(stepIndex, 0)
                            ? "bg-rose-400/50"
                            : "bg-white/[0.06]"
                          : done
                            ? "bg-emerald-400/60"
                            : current
                              ? "bg-accent-400 animate-pulse-soft"
                              : "bg-white/[0.06]"
                      }`}
                    />
                    <span
                      className={`whitespace-nowrap text-[9px] uppercase tracking-wide ${
                        current
                          ? "text-accent-300"
                          : done
                            ? "text-emerald-300/70"
                            : "text-slate-600"
                      }`}
                    >
                      {step.short}
                    </span>
                  </div>
                </div>
              );
            })}
          </div>

          {isFailed ? (
            <div className="mb-4 rounded-xl border border-rose-400/15 bg-rose-400/[0.06] p-3">
              <p className="text-xs font-medium text-rose-300">El pipeline falló</p>
              <p className="mt-1 break-words text-xs text-rose-200/70">
                {video.error || "Error desconocido. Revisa los logs del worker."}
              </p>
              <button type="button" onClick={onRetry} className="btn-ghost mt-3 !px-2.5 !py-1.5 text-xs">
                <RefreshCw className="h-3.5 w-3.5" aria-hidden />
                Reintentar
              </button>
            </div>
          ) : null}

          {isQueued ? (
            <div className="rounded-xl border border-dashed border-white/10 bg-white/[0.015] p-4 text-center">
              <p className="text-sm font-medium text-slate-300">
                {video.error
                  ? "No se pudo lanzar el pipeline"
                  : video.flow_run_id
                    ? "En cola para lanzar el pipeline"
                    : "Esperando turno en la campaña"}
              </p>
              <p
                className={`mt-1 text-xs ${
                  video.error ? "text-rose-200/80" : "text-slate-500"
                }`}
              >
                {video.error
                  ? video.error
                  : video.flow_run_id
                    ? "control ya ha creado el flow run; el estado se actualizará solo."
                    : "Se lanzará cuando se estén acabando los clips del vídeo anterior."}
              </p>
              {video.error ? (
                <button
                  type="button"
                  onClick={onRetry}
                  className="btn-ghost mt-3 !px-2.5 !py-1.5 text-xs"
                >
                  <RefreshCw className="h-3.5 w-3.5" aria-hidden />
                  Reintentar
                </button>
              ) : !video.flow_run_id && campaign.status === "active" ? (
                <button
                  type="button"
                  onClick={onProcess}
                  className="btn-primary mt-3 !px-2.5 !py-1.5 text-xs"
                >
                  <Play className="h-3.5 w-3.5" aria-hidden />
                  Procesar ahora
                </button>
              ) : null}
            </div>
          ) : null}

          {isRendering ? (
            <div>
              <p className="mb-3 flex items-center gap-2 text-xs text-slate-400">
                <Loader2 className="h-3.5 w-3.5 animate-spin text-accent-300" aria-hidden />
                Renderizando clips en el editor…
              </p>
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 xl:grid-cols-4">
                <ClipSkeleton />
                <ClipSkeleton />
                <ClipSkeleton />
              </div>
            </div>
          ) : null}

          {!isQueued && !isRendering && video.clips.length > 0 ? (
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 xl:grid-cols-4">
              {video.clips.map((clip) => (
                <ClipCard
                  key={clip.id}
                  clip={clip}
                  campaign={campaign}
                  onOpen={() => onOpenClip(clip)}
                  onApprove={() => onApprove(clip)}
                  onUploadNow={() => onUploadNow(clip)}
                  onReject={() => onReject(clip)}
                  onRestore={() => onRestore(clip)}
                />
              ))}
            </div>
          ) : null}

          {!isQueued && !isRendering && !isFailed && video.clips.length === 0 ? (
            <div className="rounded-xl border border-dashed border-white/10 bg-white/[0.015] px-4 py-8 text-center text-sm text-slate-500">
              No se generó ningún clip para este vídeo.
            </div>
          ) : null}

          {video.clips.length > 0 ? (
            <p className="mt-3 text-[11px] text-slate-600">
              {`Última actualización: ${formatDateTime(
                campaign.updated_at,
                campaign.rules.timezone,
              )}.`}
            </p>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}
