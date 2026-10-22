import { Link, NavLink } from "react-router-dom";
import {
  Activity,
  CalendarClock,
  Clapperboard,
  FolderKanban,
  LayoutDashboard,
  Plus,
  RefreshCw,
  WifiOff,
  X,
} from "lucide-react";
import type { ReactNode } from "react";
import { useCampaigns } from "../store/CampaignStore";

const navItems = [
  { to: "/", label: "Resumen", icon: LayoutDashboard, end: true },
  { to: "/campaigns", label: "Campañas", icon: FolderKanban, end: false },
  { to: "/agenda", label: "Agenda", icon: CalendarClock, end: false },
];

function Logo({ compact = false }: { compact?: boolean }) {
  return (
    <Link to="/" className="group flex items-center gap-3">
      <span className="grid h-10 w-10 place-items-center rounded-2xl bg-gradient-to-br from-accent-400 to-accent-600 text-white shadow-lg shadow-accent-600/25">
        <Clapperboard className="h-5 w-5" aria-hidden />
      </span>
      {!compact ? (
        <span className="min-w-0">
          <span className="block text-sm font-semibold tracking-tight text-white">
            tk.clip
          </span>
          <span className="block truncate text-[11px] text-slate-500">
            Control de campañas
          </span>
        </span>
      ) : null}
    </Link>
  );
}

function NavItem({
  to,
  label,
  icon: Icon,
  end,
  mobile = false,
}: {
  to: string;
  label: string;
  icon: typeof LayoutDashboard;
  end: boolean;
  mobile?: boolean;
}) {
  return (
    <NavLink
      to={to}
      end={end}
      className={({ isActive }) =>
        mobile
          ? `flex flex-1 flex-col items-center gap-1 rounded-xl px-2 py-2 text-[10px] font-medium transition ${
              isActive ? "text-accent-300" : "text-slate-500 hover:text-slate-300"
            }`
          : `flex items-center gap-3 rounded-xl px-3 py-2.5 text-sm font-medium transition ${
              isActive
                ? "bg-accent-500/10 text-accent-200 ring-1 ring-inset ring-accent-400/20"
                : "text-slate-400 hover:bg-white/[0.04] hover:text-slate-200"
            }`
      }
    >
      <Icon className={mobile ? "h-5 w-5" : "h-4 w-4"} aria-hidden />
      <span>{label}</span>
    </NavLink>
  );
}

export function Layout({ children }: { children: ReactNode }) {
  const { connected, loading, error, clearError, refresh } = useCampaigns();

  return (
    <div className="min-h-dvh">
      <aside className="fixed inset-y-0 left-0 z-30 hidden w-72 flex-col border-r border-white/[0.06] bg-ink-950/80 px-5 py-6 backdrop-blur-xl lg:flex">
        <Logo />

        <div className="mt-8">
          <p className="px-3 text-[10px] font-semibold uppercase tracking-[0.18em] text-slate-600">
            Espacio de trabajo
          </p>
          <nav className="mt-2 space-y-1">
            {navItems.map((item) => (
              <NavItem key={item.to} {...item} />
            ))}
          </nav>
        </div>

        <Link to="/campaigns/new" className="btn-primary mt-4 w-full">
          <Plus className="h-4 w-4" aria-hidden />
          Nueva campaña
        </Link>

        <div className="mt-auto space-y-3">
          <div className="rounded-2xl border border-white/[0.07] bg-white/[0.02] p-4">
            <div className="flex items-center gap-2 text-xs font-semibold text-slate-200">
              {connected ? (
                <Activity className="h-3.5 w-3.5 text-emerald-300" aria-hidden />
              ) : (
                <WifiOff className="h-3.5 w-3.5 text-rose-300" aria-hidden />
              )}
              {connected ? "Datos en vivo" : loading ? "Conectando…" : "Sin conexión"}
            </div>
            <p className="mt-1.5 text-xs leading-relaxed text-slate-500">
              Campañas, vídeos y clips desde control. Se actualiza cada 4 s.
            </p>
            <button
              type="button"
              onClick={() => void refresh()}
              className="mt-3 inline-flex items-center gap-1.5 text-xs font-medium text-slate-400 transition hover:text-white"
            >
              <RefreshCw className="h-3.5 w-3.5" aria-hidden />
              Actualizar ahora
            </button>
          </div>
          <div className="flex items-center gap-2 px-1 text-[11px] text-slate-600">
            <span
              className={`h-1.5 w-1.5 rounded-full ${
                connected ? "bg-emerald-400" : "bg-rose-400"
              }`}
            />
            control · v0.2
          </div>
        </div>
      </aside>

      <div className="lg:pl-72">
        <header className="sticky top-0 z-20 flex items-center justify-between border-b border-white/[0.06] bg-ink-950/80 px-4 py-3 backdrop-blur-xl lg:hidden">
          <Logo />
          <div className="flex items-center gap-3">
            <span
              className={`h-2 w-2 rounded-full ${
                connected ? "bg-emerald-400" : "bg-rose-400"
              }`}
              title={connected ? "Conectado a control" : "Sin conexión con control"}
            />
            <Link
              to="/campaigns/new"
              className="btn-primary !px-3 !py-2"
              aria-label="Nueva campaña"
            >
              <Plus className="h-4 w-4" />
            </Link>
          </div>
        </header>

        <main className="mx-auto w-full max-w-[1400px] px-4 pb-28 pt-6 sm:px-6 lg:px-10 lg:pb-16 lg:pt-10">
          {error ? (
            <div className="mb-4 flex items-start justify-between gap-3 rounded-2xl border border-rose-400/20 bg-rose-400/[0.08] px-4 py-3 text-sm text-rose-200">
              <div className="min-w-0">
                <p className="font-medium">No se pudo cargar el estado</p>
                <p className="mt-0.5 break-words text-xs text-rose-200/70">{error}</p>
              </div>
              <button
                type="button"
                onClick={clearError}
                className="rounded-lg p-1 text-rose-200/70 transition hover:bg-white/5 hover:text-white"
                aria-label="Cerrar error"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
          ) : null}
          {children}
        </main>
      </div>

      <nav className="safe-bottom fixed inset-x-0 bottom-0 z-30 border-t border-white/[0.07] bg-ink-950/90 px-2 pt-1 backdrop-blur-xl lg:hidden">
        <div className="mx-auto flex max-w-md items-center justify-around">
          {navItems.map((item) => (
            <NavItem key={item.to} {...item} mobile />
          ))}
          <NavLink
            to="/campaigns/new"
            className={({ isActive }) =>
              `flex flex-1 flex-col items-center gap-1 rounded-xl px-2 py-2 text-[10px] font-medium transition ${
                isActive ? "text-accent-300" : "text-slate-500 hover:text-slate-300"
              }`
            }
          >
            <span className="grid h-7 w-7 place-items-center rounded-full bg-accent-500 text-white shadow-lg shadow-accent-600/30">
              <Plus className="h-4 w-4" aria-hidden />
            </span>
            <span>Nueva</span>
          </NavLink>
        </div>
      </nav>
    </div>
  );
}
