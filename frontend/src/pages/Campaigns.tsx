import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { FolderKanban, Plus, Search, X } from "lucide-react";
import type { CampaignStatus } from "../types";
import { useCampaigns } from "../store/CampaignStore";
import { CampaignCard } from "../components/CampaignCard";
import { EmptyState, PageHeader } from "../components/ui";

const filters: Array<{ key: "all" | CampaignStatus; label: string }> = [
  { key: "all", label: "Todas" },
  { key: "active", label: "Activas" },
  { key: "paused", label: "Pausadas" },
  { key: "draft", label: "Borradores" },
  { key: "archived", label: "Archivadas" },
];

export function Campaigns() {
  const { campaigns, loading } = useCampaigns();
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState<"all" | CampaignStatus>("all");

  const filtered = useMemo(() => {
    const normalized = query.trim().toLowerCase();
    return campaigns.filter((campaign) => {
      const matchesStatus = filter === "all" || campaign.status === filter;
      const matchesQuery =
        normalized.length === 0 || campaign.name.toLowerCase().includes(normalized);
      return matchesStatus && matchesQuery;
    });
  }, [campaigns, filter, query]);

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Campañas"
        title="Todas tus campañas"
        description="Reglas, vídeos y clips agrupados por campaña. Entra en cualquiera para revisar su estado."
        actions={
          <Link to="/campaigns/new" className="btn-primary">
            <Plus className="h-4 w-4" aria-hidden />
            Nueva campaña
          </Link>
        }
      />

      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="relative w-full sm:max-w-xs">
          <Search
            className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-500"
            aria-hidden
          />
          <input
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Buscar campaña…"
            className="input !pl-9"
            aria-label="Buscar campaña"
          />
          {query ? (
            <button
              type="button"
              onClick={() => setQuery("")}
              className="absolute right-2.5 top-1/2 -translate-y-1/2 rounded-md p-1 text-slate-500 hover:text-slate-200"
              aria-label="Limpiar búsqueda"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          ) : null}
        </div>

        <div className="flex gap-1.5 overflow-x-auto no-scrollbar">
          {filters.map((item) => (
            <button
              key={item.key}
              type="button"
              onClick={() => setFilter(item.key)}
              className={`shrink-0 rounded-full border px-3 py-1.5 text-xs font-medium transition ${
                filter === item.key
                  ? "border-accent-400/30 bg-accent-500/15 text-accent-200"
                  : "border-white/[0.07] bg-white/[0.02] text-slate-400 hover:bg-white/[0.05] hover:text-slate-200"
              }`}
            >
              {item.label}
            </button>
          ))}
        </div>
      </div>

      <p className="text-xs text-slate-500">
        {filtered.length} campaña{filtered.length === 1 ? "" : "s"}
        {filter !== "all" || query ? " con los filtros actuales" : ""}
      </p>

      {loading && campaigns.length === 0 ? (
        <div className="card p-6">
          <div className="h-4 w-40 animate-pulse rounded bg-white/[0.06]" />
          <div className="mt-3 h-3 w-64 animate-pulse rounded bg-white/[0.04]" />
          <div className="mt-6 h-24 animate-pulse rounded-xl bg-white/[0.03]" />
        </div>
      ) : filtered.length > 0 ? (
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          {filtered.map((campaign) => (
            <CampaignCard key={campaign.id} campaign={campaign} />
          ))}
        </div>
      ) : (
        <EmptyState
          icon={FolderKanban}
          title="No hay campañas que coincidan"
          description="Prueba con otro filtro o crea una campaña nueva."
          action={
            <Link to="/campaigns/new" className="btn-primary">
              <Plus className="h-4 w-4" aria-hidden />
              Nueva campaña
            </Link>
          }
        />
      )}
    </div>
  );
}
