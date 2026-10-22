import { Link } from "react-router-dom";
import {
  ArrowUpRight,
  CalendarClock,
  CheckCircle2,
  Clapperboard,
  Film,
  Inbox,
} from "lucide-react";
import type { Campaign } from "../types";
import { campaignStats } from "../lib/stats";
import { formatDateTime, formatRelative } from "../lib/format";
import { StatusBadge } from "./ui";
import { CampaignRuleChips } from "./RuleChips";

export function CampaignCard({ campaign }: { campaign: Campaign }) {
  const stats = campaignStats(campaign);
  const progress = stats.clips > 0 ? Math.round((stats.uploaded / stats.clips) * 100) : 0;

  return (
    <Link
      to={`/campaigns/${campaign.id}`}
      className="card card-hover group relative min-w-0 overflow-hidden p-5"
    >
      <div
        className="pointer-events-none absolute -right-16 -top-20 h-44 w-44 rounded-full bg-accent-500/10 blur-3xl transition group-hover:bg-accent-500/15"
        aria-hidden
      />
      <div className="relative flex items-start justify-between gap-3">
        <StatusBadge status={campaign.status} kind="campaign" />
        <span className="rounded-full border border-white/[0.07] bg-white/[0.03] p-1.5 text-slate-500 transition group-hover:border-accent-400/20 group-hover:text-accent-300">
          <ArrowUpRight className="h-3.5 w-3.5" aria-hidden />
        </span>
      </div>

      <h3 className="relative mt-3 line-clamp-2 text-base font-semibold tracking-tight text-white">
        {campaign.name}
      </h3>
      <p className="mt-1 text-xs text-slate-500">
        Creada {formatRelative(campaign.created_at)}
      </p>

      <div className="mt-3">
        <CampaignRuleChips rules={campaign.rules} compact />
      </div>

      <div className="mt-4 grid grid-cols-3 gap-2 border-t border-white/[0.06] pt-4">
        <div>
          <p className="flex items-center gap-1 text-[11px] text-slate-500">
            <Film className="h-3 w-3" aria-hidden />
            Vídeos
          </p>
          <p className="mt-0.5 text-sm font-semibold text-slate-100">{stats.videos}</p>
        </div>
        <div>
          <p className="flex items-center gap-1 text-[11px] text-slate-500">
            <Clapperboard className="h-3 w-3" aria-hidden />
            Clips
          </p>
          <p className="mt-0.5 text-sm font-semibold text-slate-100">{stats.clips}</p>
        </div>
        <div>
          <p className="flex items-center gap-1 text-[11px] text-slate-500">
            <Inbox className="h-3 w-3" aria-hidden />
            Por revisar
          </p>
          <p
            className={`mt-0.5 text-sm font-semibold ${
              stats.pending > 0 ? "text-amber-300" : "text-slate-100"
            }`}
          >
            {stats.pending}
          </p>
        </div>
      </div>

      <div className="mt-4">
        <div className="flex items-center justify-between text-[11px] text-slate-500">
          <span className="flex items-center gap-1">
            <CheckCircle2 className="h-3 w-3" aria-hidden />
            {stats.uploaded} {stats.uploaded === 1 ? "subido" : "subidos"}
          </span>
          <span>{progress}%</span>
        </div>
        <div className="mt-1.5 h-1.5 overflow-hidden rounded-full bg-white/[0.06]">
          <div
            className="h-full rounded-full bg-gradient-to-r from-accent-500 to-emerald-400 transition-all"
            style={{ width: `${progress}%` }}
          />
        </div>
      </div>

      <div className="mt-4 flex min-h-[2.25rem] items-center gap-2 rounded-xl border border-white/[0.06] bg-ink-950/40 px-3 py-2">
        <CalendarClock className="h-3.5 w-3.5 shrink-0 text-slate-500" aria-hidden />
        {stats.nextUpload ? (
          <p className="truncate text-xs text-slate-400">
            Próxima subida:{" "}
            <span className="font-medium text-slate-200">
              {formatDateTime(stats.nextUpload.scheduled_at, campaign.rules.timezone)}
            </span>
          </p>
        ) : (
          <p className="text-xs text-slate-500">Sin subidas programadas</p>
        )}
      </div>
    </Link>
  );
}
