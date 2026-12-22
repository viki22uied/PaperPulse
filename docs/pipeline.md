# Data Pipeline

The pipeline loads new arXiv papers into Postgres each weekday. It records what usable information each paper states. Then it builds tested tables that you can query.

```mermaid
flowchart LR
    A[arXiv API] -->|paperpulse ingest| B[(raw)]
    A -.->|bad records| R[(raw.rejected_papers)]
    B -->|dbt| C[(staging)]
    C -->|dbt + tests| D[(marts)]
    E[Airflow] -.->|weekdays 07:00 UTC| B
    E -.-> D
    D -->|paperpulse digest| F[Daily digest]
```

## What It Covers

| Area | arXiv categories |
|---|---|
| `ai_ml` | cs.LG, cs.AI, cs.CL, cs.CV, cs.IR, cs.NE, stat.ML |
| `math_stats` | math.OC, math.ST, math.PR, math.NA, stat.ME, stat.CO |
| `finance` | q-fin.*, econ.EM |

To add a category, edit `paperpulse/warehouse/areas.py` and `warehouse/seeds/arxiv_categories.csv`.

## Information Cards

Nobody labels papers by hand. Each paper is checked for four things that make it usable. The score is the number it states.

| Card | The four checks |
|---|---|
| AI and ML | code, dataset, measured result, comparison |
| Theory | proven result, bound or rate, assumptions, numerical check |
| Finance | data source, effect size, market, sample period |

A score of 3 or 4 is **strong**, 2 is **partial**, and 0 or 1 is **vague**. The primary category decides which card a paper gets. When papers tie, the one that states more details goes first, then the newest. Scores rank papers inside an area. They do not compare a finance paper with a theory paper.

**Limits.** The checks are text rules that read only the title, abstract and author comment. A low score means "not stated there". It does not mean the paper is bad. The rules have unit tests, but their accuracy on real abstracts is not measured yet.

## Tables

| Table | One row per | Use it for |
|---|---|---|
| `marts.reading_list` | paper scoring 2 or more | what to read next |
| `marts.dim_papers` | paper (latest version) | titles, dates, links |
| `marts.fct_paper_cards` | paper | score, claim, what is missing |
| `marts.bridge_paper_topics` | paper and topic | filtering by topic |
| `marts.agg_topic_weekly` | topic and week | trends |
| `staging.stg_load_runs` | load | checking pipeline health |

## Daily Digest

`paperpulse digest` takes the top 10 new papers in each area from `marts.reading_list` and saves them as a Markdown file. It keeps a list of papers it has shown in `shown.json`, so they do not repeat. A second run on the same day rebuilds the same digest.

The digest runs in two places:

| Where | Database | Saved in |
|---|---|---|
| GitHub Actions, every weekday | temporary, rebuilt each run | `daily/` in this repo |
| Airflow, on your machine | kept, so it builds up history | `digests/` |

## Run It Locally

You need Docker with about 4 GB of memory.

```bash
docker compose -f docker-compose.pipeline.yml up --build -d
```

On Linux, first run `mkdir -p digests && export AIRFLOW_UID=$(id -u)` so Airflow can save digests there.

Open http://localhost:8080, turn on `paperpulse_daily`, and start a run. Then read the results:

```bash
docker compose -f docker-compose.pipeline.yml exec postgres psql -U paperpulse -c "select area, title, score, url from marts.reading_list where area_rank <= 5"
```

### Without Docker

You need a Postgres database. Both tools read the standard `PG*` variables.

```bash
export PGHOST=localhost PGUSER=paperpulse PGPASSWORD=... PGDATABASE=paperpulse
pip install "paperpulse[warehouse]" "dbt-core>=1.10,<1.11" "dbt-postgres>=1.9,<1.11"
paperpulse ingest
(cd warehouse && dbt build)
paperpulse digest
```

To try it with made-up papers and no network, use `paperpulse ingest --from-file tests/fixtures/arxiv_sample.xml`.

### Backfill

```bash
paperpulse ingest --area finance --start 2026-01-01 --end 2026-01-31
```

If a load reports that it hit the row limit, use a shorter window or raise `--max-results`.

## How It Handles Problems

| Problem | What happens |
|---|---|
| The same papers are fetched again | Each version is stored once. A re-run adds nothing. |
| A paper gets a new version | Both versions are kept. The marts use the latest. |
| A record has no title, abstract, category or date | It goes to `raw.rejected_papers` with the reason. |
| More than 20% of a batch is bad | The load fails and stores nothing from the batch. |
| arXiv is down | The daily load uses the arXiv listing feed, then retries. A backfill fails, because the listing only covers today. |
| One area keeps failing | dbt does not run. The marts keep the last complete data. |
| No successful load for 5 days | The freshness check fails. |
| A dbt test fails | Tables that depend on the failed one are not rebuilt, and no digest is written. |
| There are no new papers to show | The digest fails and saves nothing, because this normally means the load is broken. |

To see recent failures:

```sql
select area, started_at, error from raw.load_runs where status = 'failed' order by started_at desc;
```

## Design Choices

- **Postgres, not a cloud warehouse.** The data is small and Postgres is free to run anywhere.
- **Raw JSON is kept.** If a rule or column changes, the tables can be rebuilt without calling arXiv again.
- **Python extracts and dbt scores.** The scoring rule is in one SQL file, so changing it does not need a reload.
- **Each area is loaded separately.** arXiv has far more AI papers than finance papers. One shared row limit would lose the finance papers.
- **Overlapping windows.** Each run looks back four days, so a missed day is picked up by the next run.
