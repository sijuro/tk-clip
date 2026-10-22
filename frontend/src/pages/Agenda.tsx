import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import {
  CalendarClock,
  CheckCircle2,
  ChevronRight,
  Clock3,
  Send,
} from "lucide-react";
import { useCampaigns } from "../store/CampaignStore";
import { dayKey, formatDay, formatDateTime, formatTime } from "../lib/format";
import { recentUploads, upcomingUploads, type ClipWithContext } from "../lib/stats";
import { EmptyState, PageHeader, StatusBadge } from "../components/ui";

function groupByDay(
  items: ClipWithContext[],
): Array<{ key: string; label: string; timeZone: string; items: ClipWithContext[] }> {
  const groups = new Map<
    string,
    { key: string; label: string; timeZone: string; items: ClipWithContext[] }
  >();
  for (const item of items) {
    const timeZone = item.campaign.rules.timezone;
    const key = dayKey(item.clip.scheduled_at!, timeZone);
    if (!groups.has(key)) {
      const todayKey = dayKey(new Date().toISOString(), timeZone);
      const tomorrowKey = dayKey(
        new Date(Date.now() + 24 * 3600_000).toISOString(),
        timeZone,
      );
      const label =
        key === todayKey
          ? "Hoy"
          : key === tomorrowKey
            ? "Mañana"
            : formatDay(item.clip.scheduled_at!, timeZone);
      groups.set(key, { key, label, timeZone, items: [] });
    }
    groups.get(key)!.items.push(item);
  }
  return [...groups.values()];
}

export function Agenda() {
  const { campaigns, loading } = useCampaigns();
  const [campaignFilter, setCampaignFilter] = useState("all");
  const [showRecent, setShowRecent] = useState(true);

  const upcoming = useMemo(() => upcomingUploads(campaigns), [campaigns]);
  const filtered = useMemo(
    () =>
      upcoming.filter(
        (item) => campaignFilter === "all" || item.campaign.id === campaignFilter,
      ),
    [upcoming, campaignFilter],
  );
  const groups = useMemo(() => groupByDay(filtered), [filtered]);
  const uploaded = useMemo(
    () =>
      recentUploads(campaigns)
        .filter(
          (item) => campaignFilter === "all" || item.campaign.id === campaignFilter,
        )
        .slice(0, 8),
    [campaigns, campaignFilter],
  );

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Agenda"
        title="Qué se sube y cuándo"
        description="Horas reservadas en todas las campañas. El límite de TikTok se calcula de forma global para la cuenta."
        actions={
          <Link to="/campaigns/new" className="btn-primary">
            <CalendarClock className="h-4 w-4" aria-hidden />
            Nueva campaña
          </Link>
        }
      />

      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="flex items-center gap-2 text-xs text-slate-400">
          <span className="rounded-full border border-accent-400/20 bg-accent-500/10 px-2.5 py-1 font-medium text-accent-200">
            {filtered.length} subida{filtered.length === 1 ? "" : "s"} programada
            {filtered.length === 1 ? "" : "s"}
          </span>
          <span className="hidden items-center gap-1 text-slate-500 sm:flex">
            <Clock3 className="h-3.5 w-3.5" aria-hidden />
            Hora local de cada campaña
          </span>
        </div>
        <select
          value={campaignFilter}
          onChange={(event) => setCampaignFilter(event.target.value)}
          className="input sm:max-w-xs"
          aria-label="Filtrar por campaña"
        >
          <option value="all">Todas las campañas</option>
          {campaigns.map((campaign) => (
            <option key={campaign.id} value={campaign.id}>
              {campaign.name}
            </option>
          ))}
        </select>
      </div>

      {loading && campaigns.length === 0 ? (
        <div className="card p-6">
          <div className="h-4 w-48 animate-pulse rounded bg-white/[0.06]" />
          <div className="mt-3 h-3 w-64 animate-pulse rounded bg-white/[0.04]" />
        </div>
      ) : groups.length === 0 ? (
        <EmptyState
          icon={CalendarClock}
          title="No hay subidas programadas"
          description="Aprueba clips desde la web o desde Telegram y aparecerán aquí con su hora asignada."
        />
      ) : (
        <div className="space-y-8">
          {groups.map((group) => (
            <section key={group.key}>
              <div className="mb-3 flex items-center gap-3">
                <h2 className="text-sm font-semibold capitalize tracking-tight text-white">
                  {group.label}
                </h2>
                <span className="h-px flex-1 bg-white/[0.07]" />
                <span className="text-[11px] text-slate-500">
                  {group.items.length} clip{group.items.length === 1 ? "" : "s"}
                </span>
              </div>

              <ol className="space-y-2">
                {group.items.map(({ clip, campaign, video }) => (
                  <li key={clip.id}>
                    <Link
                      to={`/campaigns/${campaign.id}`}
                      className="group flex items-stretch gap-3 rounded-2xl border border-white/[0.06] bg-ink-900/60 p-3 transition hover:border-accent-400/25 hover:bg-ink-850/80 sm:p-4"
                    >
                      <div className="flex w-14 shrink-0 flex-col items-center justify-center border-r border-white/[0.06] pr-3">
                        <p className="text-sm font-semibold tabular-nums text-white">
                          {formatTime(clip.scheduled_at, campaign.rules.timezone)}
                        </p>
                        <p className="mt-0.5 text-[10px] text-slate-500">
                          {campaign.rules.timezone.split("/").pop()?.replace("_", " ")}
                        </p>
                      </div>

                      <div className="min-w-0 flex-1 self-center">
                        <div className="flex flex-wrap items-center gap-2">
                          <StatusBadge status={clip.status} kind="clip" />
                          {clip.decided_via === "telegram" ? (
                            <span className="pill border-sky-400/20 bg-sky-400/10 text-sky-300">
                              <Send className="h-3 w-3" aria-hidden />
                              Telegram
                            </span>
                          ) : null}
                        </div>
                        <p className="mt-1.5 truncate text-sm font-medium text-slate-100">
                          {clip.sign || "Clip sin cartel"}
                        </p>
                        <p className="truncate text-xs text-slate-500">
                          {campaign.name} · {video.title}
                        </p>
                      </div>

                      <ChevronRight
                        className="h-4 w-4 shrink-0 self-center text-slate-600 transition group-hover:text-accent-300"
                        aria-hidden
                      />
                    </Link>
                  </li>
                ))}
              </ol>
            </section>
          ))}
        </div>
      )}

      <section>
        <div className="mb-3 flex items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <CheckCircle2 className="h-4 w-4 text-emerald-300" aria-hidden />
            <h2 className="text-sm font-semibold tracking-tight text-white">
              Subidas recientes
            </h2>
          </div>
          <button
            type="button"
            onClick={() => setShowRecent((value) => !value)}
            className="text-xs font-medium text-slate-400 transition hover:text-white"
          >
            {showRecent ? "Ocultar" : "Mostrar"}
          </button>
        </div>
        {showRecent ? (
          uploaded.length > 0 ? (
            <div className="card divide-y divide-white/[0.06]">
              {uploaded.map(({ clip, campaign, video }) => (
                <Link
                  key={clip.id}
                  to={`/campaigns/${campaign.id}`}
                  className="flex items-center gap-3 p-3 transition hover:bg-white/[0.02] sm:px-4"
                >
                  <span className="grid h-8 w-8 shrink-0 place-items-center rounded-full border border-emerald-400/20 bg-emerald-400/10 text-emerald-300">
                    <CheckCircle2 className="h-4 w-4" aria-hidden />
                  </span>
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-sm text-slate-200">
                      {clip.sign || "Clip sin cartel"}
                    </p>
                    <p className="truncate text-xs text-slate-500">
                      {campaign.name} · {video.title}
                    </p>
                  </div>
                  <p className="shrink-0 text-[11px] text-slate-500">
                    {formatDateTime(clip.uploaded_at, campaign.rules.timezone)}
                  </p>
                </Link>
              ))}
            </div>
          ) : (
            <p className="rounded-2xl border border-dashed border-white/10 bg-white/[0.015] px-4 py-6 text-center text-sm text-slate-500">
              Aún no hay subidas recientes.
            </p>
          )
        ) : null}
      </section>
    </div>
  );
}
