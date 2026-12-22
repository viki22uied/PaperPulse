"""Write the day's digest from the tested ``marts.reading_list`` table.

Papers already shown are remembered in a small file next to the digests, not in
the database, so the digest also works when the database is rebuilt each run.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import psycopg

SHOWN_FILE = "shown.json"
KEEP_SHOWN_DAYS = 90

AREA_TITLES = {
    "ai_ml": "AI and Machine Learning",
    "math_stats": "Maths and Statistics",
    "finance": "Finance",
    "other": "Other Fields Using These Methods",
}


@dataclass
class Entry:
    area: str
    paper_key: str
    title: str
    claim: str
    score: int
    ingredients: dict[str, list[str]]
    missing: list[str]
    url: str


def _read_shown(path: Path, today: date) -> dict[str, str]:
    """Papers shown before today, without entries too old to matter.

    Today's own entries are left out, so a second run rebuilds the same digest.
    """
    if not path.exists():
        return {}
    shown: dict[str, str] = json.loads(path.read_text(encoding="utf-8"))
    oldest = (today - timedelta(days=KEEP_SHOWN_DAYS)).isoformat()
    return {key: day for key, day in shown.items() if oldest <= day < today.isoformat()}


def _select(
    conn: "psycopg.Connection", today: date, days: int, per_area: int, shown: list[str]
) -> list[Entry]:
    rows = conn.execute(
        """
        select area, paper_key, title, claim, score, ingredients, missing, url
        from (
            select *, row_number() over (partition by area order by area_rank) as place
            from marts.reading_list
            where published_at >= %s and not (paper_key = any(%s))
        ) as fresh
        where place <= %s
        order by area, place
        """,
        (today - timedelta(days=days), shown, per_area),
    ).fetchall()
    return [Entry(*row) for row in rows]


# A formula: no space just inside the dollar signs, so prices are left alone.
_FORMULA = re.compile(r"(\$(?!\s)[^$`]+?(?<!\s)\$(?!\d))")


def _text(value: str) -> str:
    """One line of safe Markdown. Formulas use GitHub's ``$`...`$`` form."""
    parts = _FORMULA.split(" ".join(value.split()))
    for i, part in enumerate(parts):
        if i % 2:
            parts[i] = f"$`{part[1:-1]}`$"
        else:
            parts[i] = re.sub(r"([\\\[\]<>*_`|$])", r"\\\1", part)
    return "".join(parts)


def _label(name: str) -> str:
    return name.replace("_", " ")


def render(entries: list[Entry], today: date) -> str:
    lines = [
        f"# PaperPulse Digest: {today.isoformat()}",
        "",
        f"{len(entries)} papers. The score is how many of four useful things the abstract states.",
        "",
    ]
    for area, title in AREA_TITLES.items():
        group = [entry for entry in entries if entry.area == area]
        if not group:
            continue
        lines += [f"## {title}", ""]
        for number, entry in enumerate(group, start=1):
            lines += [f"### {number}. [{_text(entry.title)}]({entry.url})", ""]
            lines.append(f"- **Score:** {entry.score}/4")
            # One sentence often covers several checks, so print it only once.
            labels: dict[str, list[str]] = {}
            if entry.claim:
                labels[_text(entry.claim)] = ["claim"]
            for name, values in sorted(entry.ingredients.items()):
                if values:
                    labels.setdefault(_text("; ".join(values)), []).append(_label(name))
            for found, names in labels.items():
                lines.append(f"- **{', '.join(names).capitalize()}:** {found}")
            if entry.missing:
                lines.append(f"- **Not stated:** {', '.join(map(_label, entry.missing))}")
            lines.append("")
    return "\n".join(lines)


def write_digest(
    conn: "psycopg.Connection",
    out_dir: str | Path,
    today: date,
    *,
    days: int = 7,
    per_area: int = 10,
) -> tuple[Path, int]:
    """Save the digest and remember its papers; returns (path, paper count)."""
    folder = Path(out_dir)
    shown = _read_shown(folder / SHOWN_FILE, today)
    entries = _select(conn, today, days, per_area, list(shown))
    if not entries:
        raise RuntimeError(
            f"no new papers from the last {days} days in marts.reading_list; "
            "check that the load and dbt build ran"
        )
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{today.isoformat()}.md"
    path.write_text(render(entries, today), encoding="utf-8")
    shown.update({entry.paper_key: today.isoformat() for entry in entries})
    (folder / SHOWN_FILE).write_text(
        json.dumps(shown, indent=0, sort_keys=True) + "\n", encoding="utf-8"
    )
    return path, len(entries)
