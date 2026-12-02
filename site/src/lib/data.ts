// Lecture des données produites par le pipeline (dossier ../data), au moment du build.
import fs from "node:fs";
import path from "node:path";

const DATA_DIR = process.env.VEILLE_DATA_DIR
  ? path.resolve(process.env.VEILLE_DATA_DIR)
  : path.resolve(process.cwd(), "..", "data");

export function readData<T>(name: string, fallback: T): T {
  try {
    return JSON.parse(fs.readFileSync(path.join(DATA_DIR, name), "utf-8")) as T;
  } catch {
    return fallback;
  }
}

export type Item = {
  id: string;
  source: "pubmed" | "clinicaltrials" | "feed";
  source_name?: string;
  title: string;
  url: string;
  authors?: string[];
  journal?: string;
  journal_ta?: string;
  journal_iso?: string;
  year?: number;
  pub_date?: string;
  pmid?: string;
  doi_display?: string | null;
  nct_id?: string;
  status?: string;
  phases?: string[];
  sponsor?: string;
  conditions?: string[];
  interventions?: string[];
  brief_summary?: string;
  abstract?: string | null;
  summary?: { text: string; model: string; basis: string; generated_at: string } | null;
  summary_text?: string | null;
  evidence: string;
  evidence_label: string;
  evidence_level?: string;
  publication_types?: string[];
  pathologies: string[];
  rare?: boolean;
  org?: string;
  feed_id?: string;
  category?: string;
  alert?: boolean;
  retracted?: boolean;
  first_seen?: string;
  last_verified?: string;
  verification?: { status: string; method: string };
};

export type Pathology = { label: string; group: "frequent" | "rare"; journal_sets: string[]; trials: string[]; pubmed: string };

export const items = readData<{ generated_at: string | null; items: Item[] }>("items.json", { generated_at: null, items: [] }).items;
export const pathologies = readData<Record<string, Pathology>>("pathologies.json", {});
export const status = readData<any>("status.json", { last_run: null, sources: {} });
export const digest = readData<any>("digest.json", { week: null, lines: [], mode: null });
export const alerts = readData<{ alerts: any[] }>("alerts.json", { alerts: [] }).alerts;
export const guidelinesDoc = readData<any>("guidelines.json", { guidelines: [], divergences: [], to_complete: [] });
export const congressesDoc = readData<any>("congresses.json", { congresses: [], to_complete: [] });
export const societiesDoc = readData<any>("societies.json", { societies: [], rare_networks: [], to_complete: [] });
export const queriesDoc = readData<any>("queries.json", { queries: [] });
export const sourcesConfig = readData<any>("sources_config.json", { feeds: [], page_watch: [] });
export const archivesIndex = readData<{ weeks: { week: string; count: number; updated: string }[] }>("archives/index.json", { weeks: [] }).weeks;
export const rejected = readData<{ rejected: any[] }>("rejected_recent.json", { rejected: [] }).rejected;
export const runs = readData<{ runs: any[] }>("runs_recent.json", { runs: [] }).runs;

export function archive(week: string) {
  return readData<any>(`archives/${week}.json`, null);
}

export const byId = new Map(items.map((i) => [i.id, i]));

export const frequentSlugs = Object.entries(pathologies).filter(([, p]) => p.group === "frequent").map(([s]) => s);
export const rareSlugs = Object.entries(pathologies).filter(([, p]) => p.group === "rare").map(([s]) => s);

export function label(slug: string): string {
  return pathologies[slug]?.label ?? slug;
}

// --- Dates ------------------------------------------------------------------
const TZ = "Europe/Paris";

export function fmtDate(iso?: string | null): string {
  if (!iso) return "non précisée";
  if (/^\d{4}$/.test(iso)) return iso;
  if (/^\d{4}-\d{2}$/.test(iso)) {
    const [y, m] = iso.split("-").map(Number);
    return new Intl.DateTimeFormat("fr-FR", { month: "short", year: "numeric", timeZone: "UTC" }).format(new Date(Date.UTC(y, m - 1, 1)));
  }
  const d = new Date(iso.length === 10 ? iso + "T12:00:00Z" : iso);
  if (isNaN(d.getTime())) return iso;
  return new Intl.DateTimeFormat("fr-FR", { day: "numeric", month: "short", year: "numeric", timeZone: TZ }).format(d);
}

export function fmtDateTime(iso?: string | null): string {
  if (!iso) return "jamais";
  const d = new Date(iso);
  return new Intl.DateTimeFormat("fr-FR", { dateStyle: "long", timeStyle: "short", timeZone: TZ }).format(d);
}

export function todayParis(): string {
  return new Intl.DateTimeFormat("en-CA", { timeZone: TZ }).format(new Date());
}

// --- Preuve -----------------------------------------------------------------
export const EVIDENCE_ORDER = ["guideline", "meta", "rct", "trial", "observational", "preclinical", "expert", "communique", "registry", "unspecified"];

export const EVIDENCE_SHORT: Record<string, string> = {
  guideline: "Recommandation",
  meta: "Méta-analyse / RS",
  rct: "RCT",
  trial: "Essai non randomisé",
  observational: "Observationnel",
  preclinical: "Préclinique / hypothèse",
  expert: "Éditorial / lettre / revue",
  communique: "Communiqué / AMM",
  registry: "Essai enregistré",
  unspecified: "Non précisé",
};

export function evidenceRank(code: string): number {
  const i = EVIDENCE_ORDER.indexOf(code);
  return i < 0 ? 99 : i;
}

export function sortByEvidence(list: Item[]): Item[] {
  return [...list].sort((a, b) => evidenceRank(a.evidence) - evidenceRank(b.evidence) || (b.pub_date ?? "").localeCompare(a.pub_date ?? ""));
}

export const failingSources = Object.entries(status.sources ?? {})
  .filter(([, s]: any) => s.status === "erreur" || s.status === "partiel")
  .map(([id, s]: any) => ({ id, ...s }));

export const journalsList = [...new Set(items.filter((i) => i.source === "pubmed").map((i) => i.journal_ta || i.journal || ""))]
  .filter(Boolean)
  .sort();

// Revues majeures (miroir de config/settings.yaml > digest.major_journals)
export const MAJOR_JOURNALS = new Set(["N Engl J Med", "Lancet", "JAMA", "BMJ", "Lancet Respir Med", "Am J Respir Crit Care Med", "Eur Respir J", "Chest", "Thorax", "Nat Med"]);

// Tri éditorial : niveau de preuve, puis revue majeure, puis date
export function sortEditorial(list: Item[]): Item[] {
  const rank = (i: Item) => {
    const r = evidenceRank(i.evidence);
    // « non précisé » d'une revue majeure passe avant l'observationnel d'une revue mineure
    return i.evidence === "unspecified" && MAJOR_JOURNALS.has(i.journal_ta ?? "") ? 3.5 : r;
  };
  return [...list].sort((a, b) =>
    rank(a) - rank(b) ||
    Number(MAJOR_JOURNALS.has(b.journal_ta ?? "")) - Number(MAJOR_JOURNALS.has(a.journal_ta ?? "")) ||
    (b.pub_date ?? "").localeCompare(a.pub_date ?? ""));
}

export function topicHref(slug: string): string {
  return pathologies[slug]?.group === "rare" ? `/maladies-rares/${slug}/` : `/pathologies/${slug}/`;
}
