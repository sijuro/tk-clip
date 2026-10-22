import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import {
  ArrowLeft,
  CalendarClock,
  CheckCircle2,
  Clapperboard,
  Clock3,
  Globe2,
  Inbox,
  Pause,
  Play,
  Plus,
  Send,
  Settings2,
  Sparkles,
  Trash2,
  X,
} from "lucide-react";
import type { CampaignRules, Clip, Video } from "../types";
import { useCampaigns } from "../store/CampaignStore";
import {
  campaignStats,
  recentUploads,
  upcomingUploads,
} from "../lib/stats";
import {
  formatDateTime,
  formatInterval,
  formatRelative,
  formatWindow,
  fromDatetimeLocal,
  toDatetimeLocal,
} from "../lib/format";
import { CampaignRuleChips } from "../components/RuleChips";
import { VideoSection } from "../components/VideoSection";
import { ClipModal } from "../components/ClipModal";
import { UpcomingList } from "../components/UpcomingList";
import {
  EmptyState,
  Field,
  SectionTitle,
  StatCard,
  StatusBadge,
  Toggle,
} from "../components/ui";

const timezones = [
  "Europe/Madrid",
  "Europe/London",
  "UTC",
  "America/Mexico_City",
  "America/Bogota",
  "America/Argentina/Buenos_Aires",
];

function RulesEditor({
  rules,
  onSave,
  onCancel,
}: {
  rules: CampaignRules;
  onSave: (rules: CampaignRules) => void;
  onCancel: () => void;
}) {
  const [draft, setDraft] = useState<CampaignRules>(rules);
  const [error, setError] = useState<string | null>(null);

  function set<K extends keyof CampaignRules>(key: K, value: CampaignRules[K]) {
    setError(null);
    setDraft((previous) => ({ ...previous, [key]: value }));
  }

  function save() {
    setError(null);
    if (draft.clip_min_seconds <= 0 || draft.clip_max_seconds <= 0) {
      setError("Las duraciones deben ser mayores que cero.");
      return;
    }
    if (draft.clip_min_seconds > draft.clip_max_seconds) {
      setError("La duración mínima no puede ser mayor que la máxima.");
      return;
    }
    if (draft.minutes_per_cut <= 0) {
      setError("Los minutos por corte deben ser mayores que cero.");
      return;
    }
    if (draft.minutes_per_cut * 60 < draft.clip_min_seconds) {
      setError(
        "Los minutos por corte deben cubrir al menos la duración mínima del clip.",
      );
      return;
    }
    onSave(draft);
  }

  return (
    <div className="card p-4 sm:p-5">
      <div className="flex items-start justify-between gap-3">
        <div>
          <h3 className="text-sm font-semibold text-white">Reglas de la campaña</h3>
          <p className="mt-0.5 text-xs text-slate-500">
            Los cambios afectan a los próximos vídeos y aprobaciones. Los clips ya
            renderizados conservan su título.
          </p>
        </div>
        <button
          type="button"
          onClick={onCancel}
          className="rounded-lg p-1.5 text-slate-500 hover:bg-white/5 hover:text-slate-200"
          aria-label="Cerrar reglas"
        >
          <X className="h-4 w-4" />
        </button>
      </div>

      <div className="mt-4 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        <Field label="Duración mínima (s)">
          <input
            type="number"
            min={5}
            value={draft.clip_min_seconds}
            onChange={(event) => set("clip_min_seconds", Number(event.target.value))}
            className="input"
          />
        </Field>
        <Field label="Duración máxima (s)">
          <input
            type="number"
            min={5}
            value={draft.clip_max_seconds}
            onChange={(event) => set("clip_max_seconds", Number(event.target.value))}
            className="input"
          />
        </Field>
        <Field
          label="Minutos por corte"
          hint="5 = 1 corte cada 5 minutos de vídeo."
        >
          <input
            type="number"
            min={0.01}
            step="any"
            value={draft.minutes_per_cut ?? 5}
            onChange={(event) =>
              set("minutes_per_cut", Number(event.target.value))
            }
            className="input"
          />
        </Field>
        <Field label="Idioma">
          <select
            value={draft.language ?? "auto"}
            onChange={(event) =>
              set("language", event.target.value === "auto" ? null : event.target.value)
            }
            className="input"
          >
            <option value="auto">Autodetectar</option>
            <option value="es">Español</option>
            <option value="en">Inglés</option>
            <option value="pt">Portugués</option>
          </select>
        </Field>
        <Field label="Intervalo entre subidas (h)">
          <input
            type="number"
            min={0.5}
            step={0.5}
            value={draft.upload_interval_hours}
            onChange={(event) =>
              set("upload_interval_hours", Number(event.target.value))
            }
            className="input"
          />
        </Field>
        <Field label="Ventana: inicio">
          <input
            type="time"
            value={draft.upload_window_start}
            onChange={(event) => set("upload_window_start", event.target.value)}
            className="input"
          />
        </Field>
        <Field label="Ventana: fin">
          <input
            type="time"
            value={draft.upload_window_end}
            onChange={(event) => set("upload_window_end", event.target.value)}
            className="input"
          />
        </Field>
        <Field label="Máximo en 24 h" hint="TikTok admite 5 borradores al día.">
          <input
            type="number"
            min={1}
            max={5}
            value={draft.max_uploads_24h}
            onChange={(event) => set("max_uploads_24h", Number(event.target.value))}
            className="input"
          />
        </Field>
        <Field label="Modo de subida">
          <select
            value={draft.mode}
            onChange={(event) =>
              set("mode", event.target.value === "direct" ? "direct" : "inbox")
            }
            className="input"
          >
            <option value="inbox">Bandeja de TikTok</option>
            <option value="direct">Publicación directa</option>
          </select>
        </Field>
        <Field label="Zona horaria">
          <select
            value={draft.timezone}
            onChange={(event) => set("timezone", event.target.value)}
            className="input"
          >
            {timezones.map((timeZone) => (
              <option key={timeZone} value={timeZone}>
                {timeZone}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Primera subida (opcional)">
          <input
            type="datetime-local"
            value={toDatetimeLocal(draft.first_upload_at)}
            onChange={(event) =>
              set(
                "first_upload_at",
                event.target.value ? fromDatetimeLocal(event.target.value) : null,
              )
            }
            className="input"
          />
        </Field>
      </div>

      <div className="mt-4 border-t border-white/[0.06] pt-4">
        <Field
          label="Reglas adicionales para DeepSeek"
          hint="Estilo, tono, tipo de ganchos o títulos. No puede cambiar el número de cortes, las duraciones ni el formato."
        >
          <textarea
            value={draft.extra_rules ?? ""}
            onChange={(event) => set("extra_rules", event.target.value)}
            rows={4}
            maxLength={4000}
            className="input resize-y"
            placeholder="Ej.: prioriza momentos polémicos; usa títulos más directos."
          />
        </Field>
      </div>

      <div className="mt-4 border-t border-white/[0.06] pt-4">
        <p className="text-xs font-semibold text-white">Título en TikTok</p>
        <p className="mt-0.5 text-xs text-slate-500">
          Se usa el sign del clip más este sufijo. DeepSeek puede cambiar el cuerpo
          del título si las reglas adicionales lo piden.
        </p>
        <div className="mt-3 grid gap-4 sm:grid-cols-2">
          <Field
            label="Menciones"
            hint="Sepáralas con espacios. Ej.: @cuenta1 @cuenta2"
          >
            <input
              value={draft.mentions ?? ""}
              onChange={(event) => set("mentions", event.target.value)}
              maxLength={500}
              className="input"
              placeholder="@cuenta1 @cuenta2"
            />
          </Field>
          <Field
            label="Hashtags"
            hint="Sepáralos con espacios. Ej.: #politica #entrevista"
          >
            <input
              value={draft.hashtags ?? ""}
              onChange={(event) => set("hashtags", event.target.value)}
              maxLength={1000}
              className="input"
              placeholder="#politica #entrevista"
            />
          </Field>
        </div>
      </div>

      <div className="mt-4">
        <Toggle
          checked={draft.notify_telegram}
          onChange={(checked) => set("notify_telegram", checked)}
          label="Avisar por Telegram"
          description="Clips generados, decisiones y subidas."
        />
      </div>

      {error ? (
        <div className="mt-4 rounded-xl border border-rose-400/20 bg-rose-400/[0.08] px-4 py-3 text-sm text-rose-200">
          {error}
        </div>
      ) : null}

      <div className="mt-4 flex justify-end gap-2">
        <button type="button" onClick={onCancel} className="btn-ghost">
          Cancelar
        </button>
        <button type="button" onClick={save} className="btn-primary">
          Guardar reglas
        </button>
      </div>
    </div>
  );
}

function AddVideosForm({
  onAdd,
  onCancel,
}: {
  onAdd: (urls: string[]) => void;
  onCancel: () => void;
}) {
  const [urls, setUrls] = useState("");
  const parsed = urls
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean);
  const invalid = parsed.filter((url) => !/^https?:\/\//i.test(url));

  return (
    <div className="card p-4 sm:p-5">
      <div className="flex items-start justify-between gap-3">
        <div>
          <h3 className="text-sm font-semibold text-white">Añadir vídeos</h3>
          <p className="mt-0.5 text-xs text-slate-500">
            Una URL por línea. Se añadirán en cola a esta campaña.
          </p>
        </div>
        <button
          type="button"
          onClick={onCancel}
          className="rounded-lg p-1.5 text-slate-500 hover:bg-white/5 hover:text-slate-200"
          aria-label="Cerrar formulario"
        >
          <X className="h-4 w-4" />
        </button>
      </div>

      <div className="mt-4 grid gap-4">
        <Field label="URLs" hint="YouTube, TikTok, Instagram… una por línea.">
          <textarea
            value={urls}
            onChange={(event) => setUrls(event.target.value)}
            rows={4}
            className="input resize-y font-mono text-xs"
            placeholder={"https://www.youtube.com/watch?v=…\nhttps://www.tiktok.com/@cuenta/video/…"}
          />
        </Field>
      </div>

      {invalid.length > 0 ? (
        <p className="mt-2 text-xs text-rose-300">
          Estas líneas no parecen URLs válidas: {invalid.join(", ")}
        </p>
      ) : null}

      <div className="mt-4 flex items-center justify-between gap-3">
        <p className="text-xs text-slate-500">
          {parsed.length} vídeo{parsed.length === 1 ? "" : "s"} listo
          {parsed.length === 1 ? "" : "s"} para la cola
        </p>
        <div className="flex gap-2">
          <button type="button" onClick={onCancel} className="btn-ghost">
            Cancelar
          </button>
          <button
            type="button"
            disabled={parsed.length === 0 || invalid.length > 0}
            onClick={() => onAdd(parsed)}
            className="btn-primary"
          >
            <Plus className="h-4 w-4" aria-hidden />
            Añadir a la cola
          </button>
        </div>
      </div>
    </div>
  );
}

export function CampaignDetail() {
  const { campaignId } = useParams<{ campaignId: string }>();
  const {
    campaigns,
    loading,
    toggleStatus,
    updateRules,
    addVideos,
    approveClip,
    uploadClipNow,
    rejectClip,
    restoreClip,
    rescheduleClip,
    retryVideo,
    processQueue,
  } = useCampaigns();

  const campaign = campaigns.find((item) => item.id === campaignId);
  const [tab, setTab] = useState<"videos" | "agenda">("videos");
  const [showRules, setShowRules] = useState(false);
  const [showAdd, setShowAdd] = useState(false);
  const [selectedVideoId, setSelectedVideoId] = useState<string | null>(null);
  const [selectedClipId, setSelectedClipId] = useState<string | null>(null);

  if (loading && campaigns.length === 0) {
    return (
      <div className="card p-8 text-center text-sm text-slate-500">
        Cargando campaña…
      </div>
    );
  }

  if (!campaign) {
    return (
      <div className="space-y-6">
        <Link
          to="/campaigns"
          className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-400 transition hover:text-white"
        >
          <ArrowLeft className="h-3.5 w-3.5" aria-hidden />
          Volver a campañas
        </Link>
        <EmptyState
          icon={Clapperboard}
          title="Campaña no encontrada"
          description="Puede que se haya eliminado o que el enlace no sea correcto."
          action={
            <Link to="/campaigns" className="btn-primary">
              Ver campañas
            </Link>
          }
        />
      </div>
    );
  }

  const stats = campaignStats(campaign);
  const campaignUpcoming = upcomingUploads(campaigns).filter(
    (item) => item.campaign.id === campaign.id,
  );
  const campaignUploaded = recentUploads(campaigns)
    .filter((item) => item.campaign.id === campaign.id)
    .slice(0, 6);
  const selectedVideo =
    campaign.videos.find((video) => video.id === selectedVideoId) ?? null;
  const selectedClip =
    selectedVideo?.clips.find((clip) => clip.id === selectedClipId) ?? null;
  const waitingVideos = campaign.videos.filter(
    (video) => video.status === "queued" && !video.flow_run_id,
  );
  const isActive = campaign.status === "active";

  function openClip(video: Video, clip: Clip) {
    setSelectedVideoId(video.id);
    setSelectedClipId(clip.id);
  }

  function closeClip() {
    setSelectedVideoId(null);
    setSelectedClipId(null);
  }

  return (
    <div className="space-y-6">
      <Link
        to="/campaigns"
        className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-400 transition hover:text-white"
      >
        <ArrowLeft className="h-3.5 w-3.5" aria-hidden />
        Campañas
      </Link>

      <div className="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <StatusBadge status={campaign.status} kind="campaign" />
            <span className="text-xs text-slate-500">
              Creada {formatRelative(campaign.created_at)}
            </span>
          </div>
          <h1 className="mt-2 text-balance text-2xl font-semibold tracking-tight text-white sm:text-3xl lg:text-4xl">
            {campaign.name}
          </h1>
          <p className="mt-2 max-w-2xl text-sm text-slate-400">
            {stats.videos} vídeo{stats.videos === 1 ? "" : "s"} · {stats.clips} clip
            {stats.clips === 1 ? "" : "s"} · {stats.pending} por revisar ·{" "}
            {stats.scheduled} programado{stats.scheduled === 1 ? "" : "s"}
          </p>
        </div>

        <div className="flex flex-wrap gap-2">
          {waitingVideos.length > 0 && isActive ? (
            <button
              type="button"
              onClick={() => void processQueue(waitingVideos[0].id)}
              title="Lanza ahora el primer vídeo pendiente de esta campaña"
              className="btn-ghost"
            >
              <Play className="h-4 w-4" aria-hidden />
              Procesar cola ({waitingVideos.length})
            </button>
          ) : null}
          <button
            type="button"
            onClick={() => void toggleStatus(campaign.id)}
            className="btn-ghost"
          >
            {isActive ? (
              <Pause className="h-4 w-4" aria-hidden />
            ) : (
              <Play className="h-4 w-4" aria-hidden />
            )}
            {isActive ? "Pausar" : "Activar"}
          </button>
          <button
            type="button"
            onClick={() => setShowRules((value) => !value)}
            className="btn-ghost"
          >
            <Settings2 className="h-4 w-4" aria-hidden />
            Reglas
          </button>
          <button
            type="button"
            onClick={() => setShowAdd((value) => !value)}
            className="btn-primary"
          >
            <Plus className="h-4 w-4" aria-hidden />
            Añadir vídeos
          </button>
        </div>
      </div>

      {campaign.status === "paused" ? (
        <div className="flex items-start gap-3 rounded-2xl border border-amber-400/15 bg-amber-400/[0.06] px-4 py-3">
          <Pause className="mt-0.5 h-4 w-4 shrink-0 text-amber-300" aria-hidden />
          <div>
            <p className="text-sm font-medium text-amber-200">Campaña pausada</p>
            <p className="mt-0.5 text-xs leading-relaxed text-slate-400">
              No se lanzarán vídeos nuevos. Las subidas ya programadas se mantienen
              hasta que las quites de la agenda.
            </p>
          </div>
        </div>
      ) : null}

      <div className="grid grid-cols-2 gap-3 sm:gap-4 xl:grid-cols-4">
        <StatCard label="Vídeos" value={stats.videos} icon={Clapperboard} />
        <StatCard label="Clips" value={stats.clips} icon={Sparkles} tone="accent" />
        <StatCard
          label="Por revisar"
          value={stats.pending}
          icon={Inbox}
          tone="warning"
        />
        <StatCard
          label="Programados"
          value={stats.scheduled}
          icon={CalendarClock}
          tone="success"
        />
      </div>

      {showRules ? (
        <RulesEditor
          rules={campaign.rules}
          onCancel={() => setShowRules(false)}
          onSave={(rules) => {
            void updateRules(campaign.id, rules)
              .then(() => setShowRules(false))
              .catch(() => {
                /* el error ya se muestra en el banner global */
              });
          }}
        />
      ) : (
        <div className="card p-4 sm:p-5">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <h2 className="text-sm font-semibold text-white">Reglas de la campaña</h2>
              <p className="mt-0.5 text-xs text-slate-500">
                Definen cómo se cortan los vídeos y cuándo se suben los clips.
              </p>
            </div>
            <button
              type="button"
              onClick={() => setShowRules(true)}
              className="text-xs font-medium text-accent-300 transition hover:text-white"
            >
              Editar
            </button>
          </div>
          <div className="mt-3">
            <CampaignRuleChips rules={campaign.rules} />
          </div>
          <div className="mt-4 flex flex-col gap-2 border-t border-white/[0.06] pt-3 text-xs text-slate-500 sm:flex-row sm:flex-wrap sm:items-center sm:gap-4">
            <span className="inline-flex items-center gap-1.5">
              <Globe2 className="h-3.5 w-3.5" aria-hidden />
              Aprobación desde web y Telegram
            </span>
            <span className="inline-flex items-center gap-1.5">
              <Send className="h-3.5 w-3.5" aria-hidden />
              {campaign.rules.notify_telegram
                ? "Avisos de Telegram activos"
                : "Avisos de Telegram desactivados"}
            </span>
            <span className="inline-flex items-center gap-1.5">
              <Clock3 className="h-3.5 w-3.5" aria-hidden />
              {formatInterval(campaign.rules.upload_interval_hours)} ·{" "}
              {formatWindow(
                campaign.rules.upload_window_start,
                campaign.rules.upload_window_end,
              )}
            </span>
          </div>
        </div>
      )}

      {showAdd ? (
        <AddVideosForm
          onCancel={() => setShowAdd(false)}
          onAdd={(urls) => {
            void addVideos(campaign.id, urls, "");
            setShowAdd(false);
          }}
        />
      ) : null}

      <div className="flex items-center gap-1 border-b border-white/[0.07]">
        <button
          type="button"
          onClick={() => setTab("videos")}
          className={`relative px-3 pb-3 pt-1 text-sm font-medium transition ${
            tab === "videos" ? "text-white" : "text-slate-500 hover:text-slate-300"
          }`}
        >
          Vídeos
          <span className="ml-1.5 rounded-full bg-white/[0.06] px-1.5 py-0.5 text-[10px] text-slate-400">
            {stats.videos}
          </span>
          {tab === "videos" ? (
            <span className="absolute inset-x-0 -bottom-px h-0.5 rounded-full bg-accent-400" />
          ) : null}
        </button>
        <button
          type="button"
          onClick={() => setTab("agenda")}
          className={`relative px-3 pb-3 pt-1 text-sm font-medium transition ${
            tab === "agenda" ? "text-white" : "text-slate-500 hover:text-slate-300"
          }`}
        >
          Agenda
          <span className="ml-1.5 rounded-full bg-white/[0.06] px-1.5 py-0.5 text-[10px] text-slate-400">
            {stats.scheduled}
          </span>
          {tab === "agenda" ? (
            <span className="absolute inset-x-0 -bottom-px h-0.5 rounded-full bg-accent-400" />
          ) : null}
        </button>
      </div>

      {tab === "videos" ? (
        <div className="space-y-3">
          {campaign.videos.length > 0 ? (
            campaign.videos.map((video, index) => (
              <VideoSection
                key={video.id}
                campaign={campaign}
                video={video}
                defaultOpen={index === 0 || video.status === "rendering"}
                onApprove={(clip) => void approveClip(clip.id)}
                onUploadNow={(clip) => void uploadClipNow(clip.id)}
                onReject={(clip) => void rejectClip(clip.id)}
                onRestore={(clip) => void restoreClip(clip.id)}
                onOpenClip={(clip) => openClip(video, clip)}
                onRetry={() => void retryVideo(video.id)}
                onProcess={() => void processQueue(video.id)}
              />
            ))
          ) : (
            <EmptyState
              icon={Clapperboard}
              title="Esta campaña aún no tiene vídeos"
              description="Añade una o varias URLs y el pipeline generará los clips con las reglas de la campaña."
              action={
                <button
                  type="button"
                  onClick={() => setShowAdd(true)}
                  className="btn-primary"
                >
                  <Plus className="h-4 w-4" aria-hidden />
                  Añadir vídeos
                </button>
              }
            />
          )}
        </div>
      ) : (
        <div className="grid gap-6 xl:grid-cols-[1fr_360px]">
          <section className="space-y-3">
            <SectionTitle
              title="Próximas subidas"
              description="Clips aprobados con hora reservada."
            />
            <div className="card p-3">
              <UpcomingList
                items={campaignUpcoming}
                emptyText="No hay clips programados en esta campaña."
              />
            </div>
          </section>

          <section className="space-y-3">
            <SectionTitle title="Subidas recientes" />
            {campaignUploaded.length > 0 ? (
              <div className="card divide-y divide-white/[0.06]">
                {campaignUploaded.map(({ clip, video }) => (
                  <div key={clip.id} className="flex items-center gap-3 p-3">
                    <span className="grid h-8 w-8 shrink-0 place-items-center rounded-full border border-emerald-400/20 bg-emerald-400/10 text-emerald-300">
                      <CheckCircle2 className="h-4 w-4" aria-hidden />
                    </span>
                    <div className="min-w-0 flex-1">
                      <p className="truncate text-sm text-slate-200">
                        {clip.sign || "Clip sin cartel"}
                      </p>
                      <p className="truncate text-xs text-slate-500">{video.title}</p>
                    </div>
                    <p className="shrink-0 text-[11px] text-slate-500">
                      {formatDateTime(clip.uploaded_at, campaign.rules.timezone)}
                    </p>
                  </div>
                ))}
              </div>
            ) : (
              <p className="rounded-2xl border border-dashed border-white/10 bg-white/[0.015] px-4 py-6 text-center text-sm text-slate-500">
                Aún no hay subidas en esta campaña.
              </p>
            )}

            <div className="card p-4">
              <p className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-slate-500">
                <Trash2 className="h-3.5 w-3.5" aria-hidden />
                Zona de seguridad
              </p>
              <p className="mt-2 text-xs leading-relaxed text-slate-500">
                Pausar la campaña no borra vídeos ni clips. Para archivar, se hará
                desde los ajustes en la versión conectada.
              </p>
            </div>
          </section>
        </div>
      )}

      <ClipModal
        clip={selectedClip}
        campaign={campaign}
        video={selectedVideo}
        onClose={closeClip}
        onApprove={() => {
          if (selectedClip) void approveClip(selectedClip.id);
        }}
        onUploadNow={() => {
          if (selectedClip) void uploadClipNow(selectedClip.id);
        }}
        onReject={() => {
          if (selectedClip) void rejectClip(selectedClip.id);
        }}
        onRestore={() => {
          if (selectedClip) void restoreClip(selectedClip.id);
        }}
        onReschedule={(isoDate) => {
          if (selectedClip) void rescheduleClip(selectedClip.id, isoDate);
        }}
      />
    </div>
  );
}
