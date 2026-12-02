// Index compact de tous les items (sans abstracts), utilisé par les pages Publications et Favoris.
import { items } from "../lib/data";

function isoWeek(iso?: string): string | null {
  if (!iso) return null;
  const d = new Date(iso.slice(0, 10) + "T12:00:00Z");
  const day = (d.getUTCDay() + 6) % 7;
  d.setUTCDate(d.getUTCDate() - day + 3);
  const firstThursday = new Date(Date.UTC(d.getUTCFullYear(), 0, 4));
  const week = 1 + Math.round(((d.getTime() - firstThursday.getTime()) / 86400000 - 3 + ((firstThursday.getUTCDay() + 6) % 7)) / 7);
  return `${d.getUTCFullYear()}-W${String(week).padStart(2, "0")}`;
}

export function GET() {
  const out = items.map((i) => ({
    id: i.id, s: i.source, sn: i.source_name, t: i.title, u: i.url,
    a: (i.authors ?? []).slice(0, 3), an: (i.authors ?? []).length,
    j: i.journal_ta || i.journal || "", jf: i.journal || "", y: i.year ?? null, d: i.pub_date ?? null,
    p: i.pmid ?? null, doi: i.doi_display ?? null, n: i.nct_id ?? null,
    e: i.evidence, el: i.evidence_label, pa: i.pathologies ?? [],
    lv: i.last_verified ?? null, vm: i.verification?.method ?? null,
    r: i.retracted ?? false, st: i.status ?? null, w: isoWeek(i.first_seen),
    sm: i.summary ? 1 : 0, ab: i.abstract ? 1 : 0,
  }));
  return new Response(JSON.stringify(out), { headers: { "content-type": "application/json; charset=utf-8" } });
}
