import { Link } from "react-router-dom";
import {
  CalendarClock,
  CheckCircle2,
  Clapperboard,
  FolderKanban,
  Inbox,
  Play,
  Plus,
} from "lucide-react";
import { useCampaigns } from "../store/CampaignStore";
import { globalStats, upcomingUploads } from "../lib/stats";
import { CampaignCard } from "../components/CampaignCard";
import { UpcomingList } from "../components/UpcomingList";
import { EmptyState, PageHeader, SectionTitle, StatCard } from "../components/ui";

export function Dashboard() {
  const { campaigns, loading, processQueue } = useCampaigns();
  const stats = globalStats(campaigns);
  const upcoming = upcomingUploads(campaigns, 6);
  const videos = campaigns.flatMap((campaign) =>
    campaign.videos.map((video) => ({ campaign, video })),
  );
  const queued = videos.filter(
    ({ campaign, video }) =>
      campaign.status === "active" && video.status === "queued" && !video.flow_run_id,
  );
  const busy = videos.some(
    ({ video }) =>
      ["downloading", "transcribing", "planning", "rendering"].includes(video.status) ||
      (video.status === "queued" && Boolean(video.flow_run_id)),
  );
  const today = new Intl.DateTimeFormat("es-ES", {
    weekday: "long",
    day: "numeric",
    month: "long",
  }).format(new Date());

  return (
    <div className="space-y-8">
      <PageHeader
        eyebrow={today}
        title="Tus campañas, de un vistazo"
        description="Lanza campañas, revisa los clips generados y controla qué se sube y cuándo. Todo desde un sitio."
        actions={
          <>
            {queued.length > 0 ? (
              <button
                type="button"
                onClick={() => void processQueue()}
                disabled={busy}
                title={
                  busy
                    ? "Ya hay un vídeo generándose; espera a que termine"
                    : "Lanza ahora el primer vídeo pendiente de la cola"
                }
                className="btn-ghost"
              >
                <Play className="h-4 w-4" aria-hidden />
                Procesar cola ({queued.length})
              </button>
            ) : null}
            <Link to="/agenda" className="btn-ghost">
              <CalendarClock className="h-4 w-4" aria-hidden />
              Ver agenda
            </Link>
            <Link to="/campaigns/new" className="btn-primary">
              <Plus className="h-4 w-4" aria-hidden />
              Nueva campaña
            </Link>
          </>
        }
      />

      <div className="grid grid-cols-2 gap-3 sm:gap-4 xl:grid-cols-4">
        <StatCard
          label="Campañas activas"
          value={stats.activeCampaigns}
          hint={`${stats.totalCampaigns} en total`}
          icon={FolderKanban}
          tone="accent"
        />
        <StatCard
          label="Clips por revisar"
          value={stats.pendingReview}
          hint="Esperando aprobación"
          icon={Inbox}
          tone="warning"
        />
        <StatCard
          label="Programados"
          value={stats.scheduled}
          hint="En la agenda"
          icon={CalendarClock}
          tone="default"
        />
        <StatCard
          label="Subidos (7 días)"
          value={stats.uploadedWeek}
          hint={`${stats.totalClips} clips generados`}
          icon={CheckCircle2}
          tone="success"
        />
      </div>

      <div className="grid gap-6 xl:grid-cols-[1fr_380px]">
        <section className="min-w-0 space-y-4">
          <SectionTitle
            title="Campañas"
            description="Cada campaña agrupa sus reglas, vídeos y clips."
            action={
              <Link
                to="/campaigns"
                className="text-xs font-medium text-accent-300 transition hover:text-white"
              >
                Ver todas
              </Link>
            }
          />
          {loading && campaigns.length === 0 ? (
            <div className="card p-6">
              <div className="h-4 w-40 animate-pulse rounded bg-white/[0.06]" />
              <div className="mt-3 h-3 w-64 animate-pulse rounded bg-white/[0.04]" />
              <div className="mt-6 h-24 animate-pulse rounded-xl bg-white/[0.03]" />
            </div>
          ) : campaigns.length > 0 ? (
            <div className="grid gap-4 md:grid-cols-2">
              {campaigns.slice(0, 4).map((campaign) => (
                <CampaignCard key={campaign.id} campaign={campaign} />
              ))}
            </div>
          ) : (
            <EmptyState
              icon={Clapperboard}
              title="Todavía no hay campañas"
              description="Crea una campaña con sus reglas y añade los primeros vídeos."
              action={
                <Link to="/campaigns/new" className="btn-primary">
                  <Plus className="h-4 w-4" aria-hidden />
                  Crear campaña
                </Link>
              }
            />
          )}
        </section>

        <aside className="min-w-0 space-y-4">
          <SectionTitle
            title="Próximas subidas"
            description="Horas reservadas en toda la cuenta."
          />
          <div className="card p-3">
            <UpcomingList items={upcoming} />
          </div>
          <div className="card p-4">
            <p className="text-xs font-semibold uppercase tracking-wider text-slate-500">
              Cómo funciona
            </p>
            <ol className="mt-3 space-y-3">
              {[
                "Creas la campaña con sus reglas y URLs.",
                "El pipeline descarga, transcribe y renderiza los clips.",
                "Apruebas desde la web o Telegram y se reserva hora.",
                "El clip se sube a la bandeja de TikTok a su hora.",
              ].map((step, index) => (
                <li key={step} className="flex gap-2.5 text-xs leading-relaxed text-slate-400">
                  <span className="grid h-5 w-5 shrink-0 place-items-center rounded-full border border-white/10 bg-white/[0.04] text-[10px] font-semibold text-slate-300">
                    {index + 1}
                  </span>
                  {step}
                </li>
              ))}
            </ol>
          </div>
        </aside>
      </div>
    </div>
  );
}
