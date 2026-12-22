"""Digest tests. The database ones need PAPERPULSE_TEST_DATABASE, a throwaway."""

import json
import os
from datetime import date

import pytest

from paperpulse.warehouse import connect
from paperpulse.warehouse.digest import Entry, _text, render, write_digest

DATABASE = os.environ.get("PAPERPULSE_TEST_DATABASE")
needs_db = pytest.mark.skipif(not DATABASE, reason="PAPERPULSE_TEST_DATABASE is not set")
MONDAY, TUESDAY = date(2026, 12, 14), date(2026, 12, 15)


@pytest.fixture
def conn():
    """Three AI papers and one finance paper, plus one that is too old."""
    with connect(dbname=DATABASE) as connection:
        connection.execute("drop schema if exists marts cascade")
        connection.execute("create schema marts")
        connection.execute(
            """
            create table marts.reading_list as
            select area, rank as area_rank, area || rank as paper_key, 'Paper ' || rank as title,
                'A claim.' as claim, 3 as score,
                '{"code": ["Code"], "dataset": []}'::jsonb as ingredients,
                array['dataset'] as missing, 'https://arxiv.org/abs/1' as url,
                day::timestamptz as published_at
            from (values ('ai_ml', 1, '2026-12-13'), ('ai_ml', 2, '2026-12-13'),
                ('ai_ml', 3, '2026-12-13'), ('finance', 1, '2026-12-13'),
                ('ai_ml', 4, '2026-01-01')) as papers (area, rank, day)
            """
        )
        yield connection
        connection.rollback()


@needs_db
def test_next_day_shows_the_next_papers(conn, tmp_path) -> None:
    path, count = write_digest(conn, tmp_path, MONDAY, per_area=2)
    assert (path.name, count) == ("2026-12-14.md", 3)
    write_digest(conn, tmp_path, TUESDAY, per_area=2)
    shown = json.loads((tmp_path / "shown.json").read_text())
    assert shown == {
        "ai_ml1": "2026-12-14", "ai_ml2": "2026-12-14", "finance1": "2026-12-14",
        "ai_ml3": "2026-12-15",
    }


@needs_db
def test_running_twice_in_a_day_gives_the_same_digest(conn, tmp_path) -> None:
    first = write_digest(conn, tmp_path, MONDAY)[0].read_text()
    assert write_digest(conn, tmp_path, MONDAY)[0].read_text() == first


@needs_db
def test_nothing_to_show_is_an_error_and_writes_nothing(conn, tmp_path) -> None:
    with pytest.raises(RuntimeError, match="no new papers"):
        write_digest(conn, tmp_path, date(2027, 6, 1))
    assert list(tmp_path.iterdir()) == []


def test_render_escapes_markup_in_paper_text() -> None:
    entry = Entry("ai_ml", "k", "A [b](x) <img>", "", 1, {"code": ["Code"]}, ["result"], "https://u")
    text = render([entry], MONDAY)
    assert "[A \\[b\\](x) \\<img\\>](https://u)" in text
    assert "**Code:** Code" in text and "**Not stated:** result" in text


@pytest.mark.parametrize(
    "raw, shown",
    [
        (r"rate $\tilde{O}(n_1)$ holds", r"rate $`\tilde{O}(n_1)`$ holds"),
        ("costs $5 million and $10 now", r"costs \$5 million and \$10 now"),
        ("$<img src=x>$", "$`<img src=x>`$"),
        (r"a_b \x", r"a\_b \\x"),
    ],
)
def test_formulas_are_kept_and_other_text_is_escaped(raw: str, shown: str) -> None:
    assert _text(raw) == shown


def test_a_sentence_that_covers_several_checks_is_printed_once() -> None:
    found = {"result": ["We gain 2%"], "comparison": ["We gain 2%"], "code": []}
    text = render([Entry("ai_ml", "k", "T", "We gain 2%", 2, found, ["code"], "https://u")], MONDAY)
    assert "- **Claim, comparison, result:** We gain 2%\n" in text
    assert text.count("We gain 2%") == 1
