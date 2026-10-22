import { Link } from "react-router-dom";
import { CalendarClock, ChevronRight } from "lucide-react";
import type { ClipWithContext } from "../lib/stats";
import { formatShortDay, formatTime } from "../lib/format";
import { StatusBadge } from "./ui";

export function UpcomingList({
  items,
  emptyText = "No hay subidas programadas.",
}: {
  items: ClipWithContext[];
  emptyText?: string;
}) {
  if (items.length === 0) {
    return (
      <div className="rounded-2xl border border-dashed border-white/10 bg-white/[0.015] px-4 py-8 text-center">
        <CalendarClock className="mx-auto h-5 w-5 text-slate-600" aria-hidden />
        <p className="mt-2 text-sm text-slate-500">{emptyText}</p>
      </div>
    );
  }

  return (
    <ol className="space-y-2">
      {items.map(({ clip, campaign, video }) => (
        <li key={clip.id}>
          <Link
            to={`/campaigns/${campaign.id}`}
            className="group flex items-center gap-3 rounded-xl border border-white/[0.06] bg-ink-900/60 p-3 transition hover:border-accent-400/25 hover:bg-ink-850/80"
          >
            <div className="w-12 shrink-0 text-center">
              <p className="text-sm font-semibold tabular-nums text-white">
                {formatTime(clip.scheduled_at, campaign.rules.timezone)}
              </p>
              <p className="text-[10px] uppercase tracking-wide text-slate-500">
                {formatShortDay(clip.scheduled_at!, campaign.rules.timezone)}
              </p>
            </div>
            <span className="h-9 w-px bg-white/[0.07]" aria-hidden />
            <div className="min-w-0 flex-1">
              <p className="truncate text-sm font-medium text-slate-200">
                {clip.sign || "Clip sin cartel"}
              </p>
              <p className="truncate text-xs text-slate-500">
                {campaign.name} · {video.title}
              </p>
            </div>
            <StatusBadge status={clip.status} kind="clip" className="hidden sm:inline-flex" />
            <ChevronRight
              className="h-4 w-4 shrink-0 text-slate-600 transition group-hover:text-accent-300"
              aria-hidden
            />
          </Link>
        </li>
      ))}
    </ol>
  );
}
