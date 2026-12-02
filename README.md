# Veille Pneumologie

Site personnel de veille scientifique en pneumologie, mis à jour automatiquement **chaque mercredi à 6h30 (heure de Paris)**.

> Règle fondamentale : toute référence affichée provient d'une source interrogée en direct et a été confirmée par une seconde interrogation indépendante. Un item non vérifié n'est jamais publié ; il est journalisé.

- **Première installation** : suivre [`GUIDE_COMPTES.md`](GUIDE_COMPTES.md) (un compte GitHub, environ 10 minutes). Hébergement : GitHub Pages.
- **Modifier les requêtes ou les sources** : voir la section « Personnaliser » ci-dessous.

---

## Architecture

```
GitHub Actions — chaque mercredi (déclencheurs 04:30 et 05:30 UTC + garde horaire Europe/Paris)
 ├─ 1. Collecte ........ PubMed (E-utilities), ClinicalTrials.gov (API v2), flux HAS / ANSM / EMA / GINA / GOLD
 ├─ 2. Dédoublonnage ... PMID > DOI > NCT > URL > titre normalisé
 ├─ 3. Classification .. type de preuve d'après les « Publication Types » NLM (sans IA)
 ├─ 4. Vérification .... PMID re-interrogé (esummary) : titre, 1er auteur, revue, année ; DOI confirmé par Crossref ;
 │                       NCT re-interrogé ; pages officielles relues. Items publiés re-vérifiés pendant 26 semaines.
 ├─ 5. Résumés LLM ..... optionnels (clé ANTHROPIC_API_KEY), abstract seul + contrôle d'ancrage automatique
 ├─ 6. Pages surveillées  empreinte des pages officielles (GOLD, GINA, PNDS HAS…) -> alerte « à revoir »
 ├─ 7. Résumé semaine .. 10 à 15 lignes, uniquement à partir d'items vérifiés
 ├─ 8. Publication ..... data/*.json commités dans le dépôt, site Astro + Pagefind construit et publié sur GitHub Pages
 └─ 9. Statut .......... échec ou exécution partielle -> le workflow échoue -> email de notification GitHub
```

| Dossier | Contenu |
|---|---|
| `config/` | **Fichiers modifiables** : thématiques et requêtes, revues, sources, recommandations, congrès, sociétés |
| `pipeline/` | Code Python du pipeline (`veille/`) et tests (`tests/`) |
| `data/` | Données produites (générées automatiquement, ne pas modifier à la main) |
| `logs/` | Journaux : `rejected.jsonl` (items rejetés), `warnings.jsonl`, `runs.jsonl` |
| `site/` | Site statique Astro (8 onglets, recherche Pagefind, favoris, exports BibTeX/RIS, mode sombre) |
| `.github/workflows/` | `veille.yml` (mise à jour + publication), `ci.yml` (tests) |

## Garanties de fiabilité

| Contrôle | Règle |
|---|---|
| Existence de la référence | PMID re-interrogé via NCBI esummary ; NCT via l'API ClinicalTrials.gov ; page officielle relue pour les actualités |
| Cohérence des métadonnées | Titre (similarité ≥ 0,95), premier auteur, revue, année ; DOI PubMed = DOI collecté |
| DOI | Affiché uniquement s'il est confirmé par Crossref (titre concordant ≥ 0,90) ; sinon seul le PMID est affiché |
| Rétractations | Détectées à chaque re-vérification (badge « Article rétracté ») |
| Type de preuve | « Publication Types » NLM (Practice Guideline, Meta-Analysis, RCT…) ; sinon « non précisé ». Niveau de preuve : « non précisé » si la source ne le fournit pas |
| Résumés LLM | Abstract seul ; tout nombre, sigle ou identifiant absent de l'abstract → résumé rejeté, abstract d'origine affiché |
| Source en panne | Aucun rejet ; données précédentes conservées ; bandeau sur le site avec la date de dernière réussite ; nouveaux items mis en attente |
| Recommandations / congrès | Fichiers tenus à la main, chaque entrée avec sa source et sa date de vérification ; pages officielles surveillées |
| Divergences entre recommandations | Jamais générées automatiquement ; saisies uniquement avec une source explicite |

## Personnaliser

Toutes les modifications se font dans `config/`, directement sur GitHub (icône crayon), puis « Commit changes ». Elles sont prises en compte à l'exécution suivante (une modification de `config/` relance aussitôt une mise à jour complète ; sinon **Actions → Veille — mise à jour et publication → Run workflow**). Le workflow « Tests » valide la configuration à chaque modification.

**Ajouter ou modifier une requête PubMed** — `config/pathologies.yaml` :
```yaml
  asthme:
    label: "Asthme (dont asthme sévère et biothérapies)"
    pubmed: '"Asthma"[MeSH] OR asthma*[tiab]'     # syntaxe PubMed standard
    journal_sets: [core, allergy]                  # ensembles de journals.yaml ; [any] = toutes revues
    trials: ["Severe Asthma"]                      # conditions ClinicalTrials.gov
    keywords: ["asthme", "dupilumab", ...]          # rattachement des actualités HAS/ANSM/EMA
```
Tester d'abord la requête sur pubmed.ncbi.nlm.nih.gov. La fenêtre de dates, la langue et les revues sont ajoutées automatiquement ; la requête complète réellement utilisée est affichée dans l'onglet *Sources et méthodologie*.

**Ajouter une revue** — `config/journals.yaml`, abréviation NLM exacte (champ « NLM Title Abbreviation » du NLM Catalog).

**Ajouter une recommandation** — `config/guidelines.yaml`, après consultation de la page officielle : renseigner `url`, `year`, `version`, `status`, `verified_on`, `verified_source` et `watch_url`.

**Ajouter un congrès** — `config/congresses.yaml` ; `confirmed: true` uniquement si les dates ont été lues sur le site de l'organisateur.

**Ajouter un flux** — `config/sources.yaml` (`feeds`), avec `url_origin`. Un flux qui échoue est signalé sur le site.

**Activer les résumés par IA** — ajouter le secret `ANTHROPIC_API_KEY` (voir le guide). Le modèle se règle dans `config/settings.yaml` (`llm.model`).

## Exécuter localement (facultatif)

```bash
cd pipeline
pip install -r requirements.txt
python -m pytest -q                                   # tests unitaires
VEILLE_NETWORK_TESTS=1 python -m pytest -q -m network # tests sur les vraies API
NCBI_EMAIL=... NCBI_API_KEY=... python -m veille.run  # exécution complète
cd ../site && npm ci && npm run dev                   # site sur http://localhost:4321
```

## Tests

- `test_verify.py` : PMID inexistant, titre/auteur/revue/année discordants, DOI incohérent → rejet ; service indisponible → mise en attente (pas de rejet) ; DOI inconnu de Crossref → masqué ; rétractation détectée ; NCT et pages officielles.
- `test_guard.py` : mercredi 6h30 Paris en heure d'hiver et d'été, semaines de changement d'heure, retard GitHub, double déclenchement bloqué.
- `test_summarize_and_misc.py` : rejet des résumés introduisant un chiffre, un nom d'essai ou une référence absents de l'abstract.
- `test_pipeline_e2e.py` : exécution complète simulée ; seuls les items confirmés sont publiés ; une panne de source conserve les données et est signalée.
- `test_network.py` : aller-retour réel PubMed → vérification ; PMID et DOI inexistants rejetés (exécutés par GitHub Actions).

## Limites connues

- **Tableau des recommandations et calendrier des congrès** : tenus à la main (pas d'API commune fiable). Pré-remplis au 18/11/2026 avec les seules entrées vérifiées ; les autres sont listées « à renseigner ».
- **Surveillance des pages** : une page officielle contenant des éléments dynamiques peut produire une fausse alerte « page modifiée » ; l'alerte invite seulement à revoir la page.
- **Flux marqués « liste tierce » ou « à tester »** dans `sources.yaml` (EMA, GINA, GOLD, ANSM pneumologie) : adresses non lues sur la page officielle de l'organisme ; leur fonctionnement est confirmé ou infirmé à la première exécution (statut affiché dans *Sources et méthodologie*).
- **Favoris** : stockés dans le navigateur (export/import pour changer d'appareil).
- **Notifications** : l'email d'échec est envoyé par GitHub au propriétaire du dépôt (réglage par défaut des notifications Actions).
