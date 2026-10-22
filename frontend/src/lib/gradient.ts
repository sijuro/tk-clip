const gradients = [
  "from-violet-500/45 via-fuchsia-500/15 to-ink-950",
  "from-sky-500/40 via-cyan-500/15 to-ink-950",
  "from-emerald-500/35 via-teal-500/15 to-ink-950",
  "from-amber-500/35 via-orange-500/15 to-ink-950",
  "from-rose-500/35 via-pink-500/15 to-ink-950",
];

export function gradientFor(id: string): string {
  let hash = 0;
  for (let index = 0; index < id.length; index += 1) {
    hash = (hash * 31 + id.charCodeAt(index)) % 997;
  }
  return gradients[hash % gradients.length];
}
