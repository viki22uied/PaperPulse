"""Loader tests against a real Postgres.

Skipped unless PAPERPULSE_TEST_DATABASE names a throwaway database: these tests
drop the `raw` schema, so they never use PGDATABASE.
"""

import os
import sys
from datetime import date
from pathlib import Path

import pytest

from paperpulse.cli import main
from paperpulse.models import Paper
from paperpulse.warehouse import connect, ingest_area, load

DATABASE = os.environ.get("PAPERPULSE_TEST_DATABASE")
needs_db = pytest.mark.skipif(not DATABASE, reason="PAPERPULSE_TEST_DATABASE is not set")
SAMPLE = Path(__file__).parent / "fixtures" / "arxiv_sample.xml"
WINDOW = (date(2026, 12, 14), date(2026, 12, 18))


@pytest.fixture
def conn():
    with connect(dbname=DATABASE) as connection:
        connection.execute("drop schema if exists raw cascade")
        connection.commit()
        yield connection


def _sample(*_) -> list[Paper]:
    return load.read_atom_file(str(SAMPLE))


def _one(conn, sql: str):
    return conn.execute(sql).fetchone()[0]


@needs_db
def test_load_stores_good_records_and_sets_bad_ones_aside(conn) -> None:
    result = ingest_area(conn, "ai_ml", *WINDOW, fetch=_sample)
    assert (result.fetched, result.new, result.rejected) == (10, 9, 1)
    assert _one(conn, "select count(*) from raw.cards") == 9
    assert _one(conn, "select reason from raw.rejected_papers") == "missing abstract"


@needs_db
def test_loading_twice_adds_nothing(conn) -> None:
    ingest_area(conn, "ai_ml", *WINDOW, fetch=_sample)
    again = ingest_area(conn, "finance", *WINDOW, fetch=_sample)
    assert again.new == 0
    assert _one(conn, "select count(*) from raw.papers") == 9


@needs_db
def test_refetch_fills_gaps_but_never_erases(conn) -> None:
    def paper(**extra) -> Paper:
        values = {"abstract": "A.", "categories": ["cs.LG"], "published": _sample()[0].published}
        return Paper(id="1v1", title="T", **{**values, **extra})

    ingest_area(conn, "ai_ml", *WINDOW, fetch=lambda *_: [paper(comment="5 pages")])
    ingest_area(conn, "ai_ml", *WINDOW, fetch=lambda *_: [paper(journal_ref="JMLR")])
    payload = _one(conn, "select payload from raw.papers")
    assert (payload["comment"], payload["journal_ref"]) == ("5 pages", "JMLR")


@needs_db
def test_mostly_bad_batch_loads_nothing_and_is_recorded(conn) -> None:
    bad = [Paper(id="1v1", title="", abstract="")]
    with pytest.raises(ValueError, match="invalid"):
        ingest_area(conn, "ai_ml", *WINDOW, fetch=lambda *_: _sample()[:1] + bad)
    assert _one(conn, "select count(*) from raw.papers") == 0
    assert _one(conn, "select status from raw.load_runs") == "failed"
    assert "invalid" in _one(conn, "select error from raw.load_runs")


@needs_db
def test_hitting_the_row_limit_is_flagged(conn) -> None:
    result = ingest_area(conn, "ai_ml", *WINDOW, max_results=10, fetch=_sample)
    assert result.truncated


def test_fetch_sends_the_date_window(monkeypatch) -> None:
    seen = {}
    monkeypatch.setattr(
        load.arxiv, "fetch_recent", lambda cats, **kw: seen.update(kw) or []
    )
    load.fetch_arxiv(["cs.LG"], *WINDOW, 50)
    assert seen["extra_query"] == "submittedDate:[202612140000 TO 202612182359]"
    assert seen["max_results"] == 50


def test_backfill_does_not_fall_back_to_todays_listing(monkeypatch) -> None:
    def blocked(*_, **__):
        raise TimeoutError

    monkeypatch.setattr(load.arxiv, "fetch_recent", blocked)
    monkeypatch.setattr(load.arxiv, "fetch_listing", lambda *_: pytest.fail("used listing"))
    with pytest.raises(TimeoutError):
        load.fetch_arxiv(["cs.LG"], date(2020, 1, 1), date(2020, 1, 2), 50)


def test_missing_extra_tells_you_what_to_install(monkeypatch, capsys) -> None:
    monkeypatch.setitem(sys.modules, "psycopg", None)
    assert main(["ingest"]) == 1
    assert "paperpulse[warehouse]" in "".join(capsys.readouterr().err.split())
