"""Extract from arXiv and load the raw layer.

Safe to re-run: a paper version is stored once, however often it is fetched.
Papers and cards for a run commit together, so a crash leaves no half-loaded
data. The run record commits separately, so a failure is still recorded.
"""

from __future__ import annotations

import re
import sys
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import date, datetime
from importlib.resources import files
from typing import TYPE_CHECKING, Any
from xml.etree import ElementTree as ET

from .. import cards
from ..models import Paper
from ..sources import arxiv
from .areas import AREAS

if TYPE_CHECKING:
    import psycopg

SOURCE = "arxiv"
# Above this share of bad records, assume the feed format changed and stop.
MAX_REJECTED_SHARE = 0.2

Fetcher = Callable[[list[str], date, date, int], list[Paper]]


@dataclass
class LoadResult:
    run_id: int
    area: str
    fetched: int
    new: int
    rejected: int
    truncated: bool


def connect(**overrides: Any) -> "psycopg.Connection":
    """Connect using the standard ``PG*`` environment variables."""
    try:
        import psycopg
    except ImportError as exc:
        raise RuntimeError(
            'The warehouse needs an extra: pip install "paperpulse[warehouse]"'
        ) from exc
    return psycopg.connect(**overrides)


def fetch_arxiv(
    categories: list[str], start: date, end: date, max_results: int
) -> list[Paper]:
    """Papers submitted between two dates, falling back to today's listing."""
    window = f"submittedDate:[{start:%Y%m%d}0000 TO {end:%Y%m%d}2359]"
    try:
        return arxiv.fetch_recent(
            categories, max_results=max_results, extra_query=window, timeout=30.0
        )
    except arxiv.API_FAILURES as exc:
        # The listing only covers today, so it cannot stand in for a backfill.
        if end < date.today():
            raise
        print(f"arXiv search failed ({exc}); using today's listing.", file=sys.stderr)
        return arxiv.fetch_listing(categories)[:max_results]


def read_atom_file(path: str) -> list[Paper]:
    """Papers from a saved arXiv API response. Used by tests and the demo."""
    return arxiv.parse_feed(ET.parse(path).getroot())


def _problem(paper: Paper) -> str | None:
    """Why this record cannot be stored, or None when it is fine."""
    if not paper.id:
        return "missing id"
    if not paper.title:
        return "missing title"
    if not paper.abstract:
        return "missing abstract"
    if not paper.categories:
        return "missing categories"
    if paper.published is None:
        return "missing or unreadable published date"
    return None


def _payload(paper: Paper) -> dict[str, Any]:
    """JSON-ready record. Empty fields are left out so they can be filled later."""
    record: dict[str, Any] = {}
    for key, value in asdict(paper).items():
        if isinstance(value, datetime):
            value = value.isoformat()
        if value:
            record[key] = value
    return record


def _base_id(paper_id: str) -> str:
    return re.sub(r"v\d+$", "", paper_id)


def _store(conn: "psycopg.Connection", run_id: int, papers: list[Paper]) -> tuple[int, int]:
    """Write one batch; returns (new, rejected)."""
    from psycopg.types.json import Jsonb

    new = rejected = 0
    with conn.cursor() as cur:
        for paper in papers:
            reason = _problem(paper)
            if reason:
                cur.execute(
                    "insert into raw.rejected_papers (run_id, reason, payload) values (%s, %s, %s)",
                    (run_id, reason, Jsonb(_payload(paper))),
                )
                rejected += 1
                continue

            key = (SOURCE, _base_id(paper.id), paper.version)
            # A stored version keeps its values; a later fetch only fills gaps
            # (the listing feed has no comment or journal reference).
            cur.execute(
                """
                insert into raw.papers
                    (source, paper_id, version, payload, first_run_id, last_run_id)
                values (%s, %s, %s, %s, %s, %s)
                on conflict (source, paper_id, version) do update
                    set payload = excluded.payload || papers.payload,
                        last_seen_at = now(),
                        last_run_id = excluded.last_run_id
                returning first_run_id
                """,
                (*key, Jsonb(_payload(paper)), run_id, run_id),
            )
            row = cur.fetchone()
            # A paper can sit in two areas; the first run to see it counts it.
            new += int(row is not None and row[0] == run_id)

            card = cards.extract(paper)
            cur.execute(
                """
                insert into raw.cards
                    (source, paper_id, version, extractor_version, kind, claim, ingredients)
                values (%s, %s, %s, %s, %s, %s, %s)
                on conflict (source, paper_id, version, extractor_version) do update
                    set kind = excluded.kind, claim = excluded.claim,
                        ingredients = excluded.ingredients, extracted_at = now()
                """,
                (*key, cards.EXTRACTOR_VERSION, card.kind, card.claim, Jsonb(card.ingredients)),
            )
    return new, rejected


def ingest_area(
    conn: "psycopg.Connection",
    area: str,
    start: date,
    end: date,
    *,
    max_results: int = 3000,
    fetch: Fetcher = fetch_arxiv,
) -> LoadResult:
    """Fetch one area for a date window and load it, recording the run."""
    if area not in AREAS:
        raise KeyError(f"unknown area {area!r}; available: {sorted(AREAS)}")
    if start > end:
        raise ValueError(f"window starts after it ends: {start} > {end}")

    conn.execute(files(__package__).joinpath("schema.sql").read_bytes())
    row = conn.execute(
        "insert into raw.load_runs (area, window_start, window_end)"
        " values (%s, %s, %s) returning run_id",
        (area, start, end),
    ).fetchone()
    assert row is not None
    run_id = int(row[0])
    conn.commit()

    try:
        papers = fetch(AREAS[area], start, end, max_results)
        truncated = len(papers) >= max_results
        new, rejected = _store(conn, run_id, papers)
        if papers and rejected / len(papers) > MAX_REJECTED_SHARE:
            raise ValueError(f"{rejected} of {len(papers)} records are invalid; nothing loaded")
        conn.execute(
            """
            update raw.load_runs
            set status = 'success', finished_at = now(), rows_fetched = %s,
                rows_new = %s, rows_rejected = %s, truncated = %s
            where run_id = %s
            """,
            (len(papers), new, rejected, truncated, run_id),
        )
        conn.commit()
    except Exception as exc:
        conn.rollback()
        conn.execute(
            "update raw.load_runs set status = 'failed', finished_at = now(), error = %s"
            " where run_id = %s",
            (f"{type(exc).__name__}: {exc}"[:1000], run_id),
        )
        conn.commit()
        raise
    return LoadResult(run_id, area, len(papers), new, rejected, truncated)
