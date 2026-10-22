import { useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import {
  ArrowLeft,
  ArrowRight,
  Clapperboard,
  Info,
  Plus,
  Sparkles,
  Type,
} from "lucide-react";
import type { CampaignRules } from "../types";
import { defaultRules } from "../lib/defaults";
import { useCampaigns } from "../store/CampaignStore";
import { CampaignRuleChips } from "../components/RuleChips";
import { Field, PageHeader, Toggle } from "../components/ui";

const timezones = [
  "Europe/Madrid",
  "Europe/London",
  "UTC",
  "America/Mexico_City",
  "America/Bogota",
  "America/Argentina/Buenos_Aires",
];

export function NewCampaign() {
  const navigate = useNavigate();
  const { addCampaign } = useCampaigns();
  const [name, setName] = useState("");
  const [rules, setRules] = useState<CampaignRules>({ ...defaultRules });
  const [urls, setUrls] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const parsedUrls = urls
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean);
  const invalidUrls = parsedUrls.filter((url) => !/^https?:\/\//i.test(url));
  const titlePreview = [
    "Tu gancho aquí",
    (rules.mentions ?? "").trim(),
    (rules.hashtags ?? "").trim(),
  ]
    .filter(Boolean)
    .join(" ");

  function setRule<K extends keyof CampaignRules>(key: K, value: CampaignRules[K]) {
    setRules((previous) => ({ ...previous, [key]: value }));
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);

    if (!name.trim()) {
      setError("Ponle un nombre a la campaña.");
      return;
    }
    if (rules.clip_min_seconds <= 0 || rules.clip_max_seconds <= 0) {
      setError("Las duraciones deben ser mayores que cero.");
      return;
    }
    if (rules.clip_min_seconds > rules.clip_max_seconds) {
      setError("La duración mínima no puede ser mayor que la máxima.");
      return;
    }
    if (rules.minutes_per_cut <= 0) {
      setError("Los minutos por corte deben ser mayores que cero.");
      return;
    }
    if (rules.minutes_per_cut * 60 < rules.clip_min_seconds) {
      setError(
        "Los minutos por corte deben cubrir al menos la duración mínima del clip.",
      );
      return;
    }
    if (rules.upload_interval_hours <= 0) {
      setError("El intervalo entre subidas debe ser mayor que cero.");
      return;
    }
    if (invalidUrls.length > 0) {
      setError(`Estas líneas no son URLs válidas: ${invalidUrls.join(", ")}`);
      return;
    }

    setSubmitting(true);
    try {
      const campaign = await addCampaign({
        name: name.trim(),
        rules,
        urls: parsedUrls,
      });
      navigate(`/campaigns/${campaign.id}`);
    } catch (reason) {
      setError(
        reason instanceof Error
          ? reason.message
          : "No se pudo crear la campaña.",
      );
    } finally {
      setSubmitting(false);
    }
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

      <PageHeader
        eyebrow="Nueva campaña"
        title="Define las reglas y lanza la primera tanda"
        description="Las reglas se aplican a todos los vídeos de la campaña. Podrás cambiarlas más adelante; afectarán a los próximos vídeos y aprobaciones."
      />

      <form onSubmit={handleSubmit} className="grid gap-6 lg:grid-cols-[1fr_380px]">
        <div className="space-y-5">
          <section className="card p-4 sm:p-5">
            <div className="flex items-center gap-2">
              <span className="grid h-8 w-8 place-items-center rounded-xl border border-white/10 bg-white/[0.04] text-slate-300">
                <Clapperboard className="h-4 w-4" aria-hidden />
              </span>
              <div>
                <h2 className="text-sm font-semibold text-white">Identidad</h2>
                <p className="text-xs text-slate-500">Nombre visible en toda la web.</p>
              </div>
            </div>
            <div className="mt-4">
              <Field label="Nombre de la campaña">
                <input
                  value={name}
                  onChange={(event) => setName(event.target.value)}
                  className="input"
                  placeholder="Ej.: Mario Riorda · Entrevistas"
                  autoFocus
                />
              </Field>
            </div>
          </section>

          <section className="card p-4 sm:p-5">
            <div className="flex items-center gap-2">
              <span className="grid h-8 w-8 place-items-center rounded-xl border border-white/10 bg-white/[0.04] text-slate-300">
                <Sparkles className="h-4 w-4" aria-hidden />
              </span>
              <div>
                <h2 className="text-sm font-semibold text-white">Cortes</h2>
                <p className="text-xs text-slate-500">
                  Qué trozos del vídeo se convierten en clips.
                </p>
              </div>
            </div>

            <div className="mt-4 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
              <Field label="Duración mínima (s)">
                <input
                  type="number"
                  min={5}
                  value={rules.clip_min_seconds}
                  onChange={(event) =>
                    setRule("clip_min_seconds", Number(event.target.value))
                  }
                  className="input"
                />
              </Field>
              <Field label="Duración máxima (s)">
                <input
                  type="number"
                  min={5}
                  value={rules.clip_max_seconds}
                  onChange={(event) =>
                    setRule("clip_max_seconds", Number(event.target.value))
                  }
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
                  value={rules.minutes_per_cut}
                  onChange={(event) =>
                    setRule("minutes_per_cut", Number(event.target.value))
                  }
                  className="input"
                />
              </Field>
              <Field label="Idioma">
                <select
                  value={rules.language ?? "auto"}
                  onChange={(event) =>
                    setRule(
                      "language",
                      event.target.value === "auto" ? null : event.target.value,
                    )
                  }
                  className="input"
                >
                  <option value="auto">Autodetectar</option>
                  <option value="es">Español</option>
                  <option value="en">Inglés</option>
                  <option value="pt">Portugués</option>
                </select>
              </Field>
            </div>

            <div className="mt-4">
              <Field
                label="Reglas adicionales para DeepSeek"
                hint="Estilo, tono, tipo de ganchos o títulos. No puede cambiar el número de cortes, las duraciones ni el formato."
              >
                <textarea
                  value={rules.extra_rules}
                  onChange={(event) =>
                    setRule("extra_rules", event.target.value)
                  }
                  rows={4}
                  maxLength={4000}
                  className="input resize-y"
                  placeholder="Ej.: prioriza momentos polémicos; usa títulos más directos y evita palabras genéricas."
                />
              </Field>
            </div>
          </section>

          <section className="card p-4 sm:p-5">
            <div className="flex items-center gap-2">
              <span className="grid h-8 w-8 place-items-center rounded-xl border border-white/10 bg-white/[0.04] text-slate-300">
                <Type className="h-4 w-4" aria-hidden />
              </span>
              <div>
                <h2 className="text-sm font-semibold text-white">Título en TikTok</h2>
                <p className="text-xs text-slate-500">
                  Por defecto se usa el sign del clip más este sufijo.
                </p>
              </div>
            </div>

            <div className="mt-4 grid gap-4 sm:grid-cols-2">
              <Field
                label="Menciones"
                hint="Sepáralas con espacios. Ej.: @cuenta1 @cuenta2"
              >
                <input
                  value={rules.mentions}
                  onChange={(event) => setRule("mentions", event.target.value)}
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
                  value={rules.hashtags}
                  onChange={(event) => setRule("hashtags", event.target.value)}
                  maxLength={1000}
                  className="input"
                  placeholder="#politica #entrevista"
                />
              </Field>
            </div>

            <div className="mt-4 rounded-xl border border-white/[0.06] bg-ink-950/40 p-3">
              <p className="text-[11px] uppercase tracking-wider text-slate-500">
                Vista previa del título
              </p>
              <p className="mt-1 text-sm leading-relaxed text-slate-300">
                {titlePreview}
              </p>
            </div>
            <p className="mt-2 flex items-start gap-1.5 text-[11px] leading-relaxed text-slate-500">
              <Info className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden />
              DeepSeek puede cambiar el cuerpo del título con las reglas adicionales,
              pero las menciones y hashtags se añaden siempre. En modo bandeja TikTok
              no acepta título por API; se mostrará en la web y Telegram para copiarlo.
            </p>
          </section>

          <section className="card p-4 sm:p-5">
            <div className="flex items-center gap-2">
              <span className="grid h-8 w-8 place-items-center rounded-xl border border-white/10 bg-white/[0.04] text-slate-300">
                <Plus className="h-4 w-4" aria-hidden />
              </span>
              <div>
                <h2 className="text-sm font-semibold text-white">Subidas</h2>
                <p className="text-xs text-slate-500">
                  Cómo se reparten las horas de los clips aprobados.
                </p>
              </div>
            </div>

            <div className="mt-4 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
              <Field label="Intervalo entre subidas (h)">
                <input
                  type="number"
                  min={0.5}
                  step={0.5}
                  value={rules.upload_interval_hours}
                  onChange={(event) =>
                    setRule("upload_interval_hours", Number(event.target.value))
                  }
                  className="input"
                />
              </Field>
              <Field label="Ventana: inicio">
                <input
                  type="time"
                  value={rules.upload_window_start}
                  onChange={(event) =>
                    setRule("upload_window_start", event.target.value)
                  }
                  className="input"
                />
              </Field>
              <Field label="Ventana: fin">
                <input
                  type="time"
                  value={rules.upload_window_end}
                  onChange={(event) =>
                    setRule("upload_window_end", event.target.value)
                  }
                  className="input"
                />
              </Field>
              <Field label="Máximo en 24 h" hint="TikTok admite 5 borradores al día.">
                <input
                  type="number"
                  min={1}
                  max={5}
                  value={rules.max_uploads_24h}
                  onChange={(event) =>
                    setRule("max_uploads_24h", Number(event.target.value))
                  }
                  className="input"
                />
              </Field>
              <Field label="Modo de subida">
                <select
                  value={rules.mode}
                  onChange={(event) =>
                    setRule(
                      "mode",
                      event.target.value === "direct" ? "direct" : "inbox",
                    )
                  }
                  className="input"
                >
                  <option value="inbox">Bandeja de TikTok</option>
                  <option value="direct">Publicación directa</option>
                </select>
              </Field>
              <Field label="Zona horaria">
                <select
                  value={rules.timezone}
                  onChange={(event) => setRule("timezone", event.target.value)}
                  className="input"
                >
                  {timezones.map((timeZone) => (
                    <option key={timeZone} value={timeZone}>
                      {timeZone}
                    </option>
                  ))}
                </select>
              </Field>
            </div>

            <div className="mt-4">
              <Toggle
                checked={rules.notify_telegram}
                onChange={(checked) => setRule("notify_telegram", checked)}
                label="Avisar por Telegram"
                description="Clips generados, decisiones y subidas. También podrás aprobar desde ahí."
              />
            </div>
          </section>

          <section className="card p-4 sm:p-5">
            <div className="flex items-center gap-2">
              <span className="grid h-8 w-8 place-items-center rounded-xl border border-white/10 bg-white/[0.04] text-slate-300">
                <Plus className="h-4 w-4" aria-hidden />
              </span>
              <div>
                <h2 className="text-sm font-semibold text-white">Vídeos iniciales</h2>
                <p className="text-xs text-slate-500">
                  Opcional. Puedes añadir más después desde la campaña.
                </p>
              </div>
            </div>

            <div className="mt-4 grid gap-4">
              <Field
                label="URLs"
                hint="Una por línea. YouTube, TikTok, Instagram…"
              >
                <textarea
                  value={urls}
                  onChange={(event) => setUrls(event.target.value)}
                  rows={4}
                  className="input resize-y font-mono text-xs"
                  placeholder={"https://www.youtube.com/watch?v=…\nhttps://www.tiktok.com/@cuenta/video/…"}
                />
              </Field>
            </div>
          </section>

          {error ? (
            <div className="rounded-xl border border-rose-400/20 bg-rose-400/[0.08] px-4 py-3 text-sm text-rose-200">
              {error}
            </div>
          ) : null}
        </div>

        <aside className="space-y-4 lg:sticky lg:top-6 lg:self-start">
          <div className="card overflow-hidden">
            <div className="border-b border-white/[0.06] bg-white/[0.02] px-4 py-3">
              <p className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                Resumen
              </p>
            </div>
            <div className="space-y-4 p-4">
              <div>
                <p className="text-[11px] uppercase tracking-wider text-slate-500">
                  Campaña
                </p>
                <p className="mt-1 text-sm font-medium text-white">
                  {name.trim() || "Sin nombre"}
                </p>
              </div>

              <div>
                <p className="text-[11px] uppercase tracking-wider text-slate-500">
                  Reglas
                </p>
                <div className="mt-1.5">
                  <CampaignRuleChips rules={rules} compact />
                </div>
              </div>

              <div className="grid grid-cols-2 gap-3 border-t border-white/[0.06] pt-3">
                <div>
                  <p className="text-[11px] text-slate-500">Vídeos en cola</p>
                  <p className="mt-0.5 text-lg font-semibold text-white">
                    {parsedUrls.length}
                  </p>
                </div>
                <div>
                  <p className="text-[11px] text-slate-500">Máx. por 24 h</p>
                  <p className="mt-0.5 text-lg font-semibold text-white">
                    {rules.max_uploads_24h}
                  </p>
                </div>
              </div>

              <div className="rounded-xl border border-white/[0.06] bg-ink-950/40 p-3">
                <p className="flex items-start gap-2 text-[11px] leading-relaxed text-slate-500">
                  <Info className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden />
                  La hora de cada clip se asigna al aprobarlo, respetando el intervalo,
                  la ventana y el límite global de TikTok.
                </p>
              </div>

              <button
                type="submit"
                disabled={submitting}
                className="btn-primary w-full"
              >
                <Plus className="h-4 w-4" aria-hidden />
                {submitting ? "Creando y lanzando…" : "Crear campaña"}
              </button>
              <Link
                to="/campaigns"
                className="flex items-center justify-center gap-1.5 text-xs text-slate-500 transition hover:text-slate-300"
              >
                Cancelar y volver
                <ArrowRight className="h-3.5 w-3.5" aria-hidden />
              </Link>
            </div>
          </div>

          <div className="rounded-2xl border border-accent-400/15 bg-accent-500/[0.05] p-4">
            <p className="text-xs font-semibold text-accent-200">Siguiente paso</p>
            <p className="mt-1 text-xs leading-relaxed text-slate-400">
              Al crear la campaña se lanzan los flow runs de Prefect. Verás el progreso
              en vivo en el detalle y podrás aprobar los clips cuando estén listos.
            </p>
          </div>
        </aside>
      </form>
    </div>
  );
}
