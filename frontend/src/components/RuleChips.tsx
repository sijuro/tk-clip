import type { ReactNode } from "react";
import {
  CalendarClock,
  Clock3,
  Globe2,
  Inbox,
  Scissors,
  Send,
  Timer,
  Type,
  UploadCloud,
  type LucideIcon,
} from "lucide-react";
import type { CampaignRules } from "../types";
import { formatInterval, formatWindow, timezoneLabel } from "../lib/format";

export function RuleChip({
  icon: Icon,
  children,
}: {
  icon: LucideIcon;
  children: ReactNode;
}) {
  return (
    <span className="inline-flex items-center gap-1.5 rounded-lg border border-white/[0.07] bg-white/[0.03] px-2.5 py-1.5 text-xs text-slate-300">
      <Icon className="h-3.5 w-3.5 text-slate-500" aria-hidden />
      {children}
    </span>
  );
}

export function CampaignRuleChips({
  rules,
  compact = false,
}: {
  rules: CampaignRules;
  compact?: boolean;
}) {
  const titleSuffix = [rules.mentions, rules.hashtags]
    .map((value) => (value ?? "").trim())
    .filter(Boolean)
    .join(" ");

  return (
    <div className="flex flex-wrap gap-1.5">
      <RuleChip icon={Scissors}>
        {rules.clip_min_seconds}–{rules.clip_max_seconds}s
      </RuleChip>
      <RuleChip icon={Scissors}>
        {rules.minutes_per_cut ?? 5} min/corte
      </RuleChip>
      <RuleChip icon={Timer}>{formatInterval(rules.upload_interval_hours)}</RuleChip>
      <RuleChip icon={Clock3}>
        {formatWindow(rules.upload_window_start, rules.upload_window_end)}
      </RuleChip>
      {!compact ? (
        <>
          <RuleChip icon={UploadCloud}>máx. {rules.max_uploads_24h}/24 h</RuleChip>
          <RuleChip icon={rules.mode === "inbox" ? Inbox : Send}>
            {rules.mode === "inbox" ? "Bandeja TikTok" : "Publicación directa"}
          </RuleChip>
          <RuleChip icon={Globe2}>{timezoneLabel(rules.timezone)}</RuleChip>
          {titleSuffix ? (
            <RuleChip icon={Type}>{titleSuffix}</RuleChip>
          ) : null}
          {rules.notify_telegram ? (
            <RuleChip icon={CalendarClock}>Telegram activo</RuleChip>
          ) : null}
        </>
      ) : null}
    </div>
  );
}
