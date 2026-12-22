"""Pick a random sample of loaded papers for the accuracy check.

The order comes from a hash of the paper id, so the sample does not depend on
the card rules and the same database always gives the same papers. Half goes to
`dev`, for improving the rules. The other half goes to `test`, for scoring only.
"""

import json
from pathlib import Path

from paperpulse.warehouse import connect

PER_AREA = {"ai_ml": 50, "math_stats": 26, "finance": 24}

with connect() as conn:
    rows = conn.execute(
        """
        select papers.area, papers.place, papers.paper_id, papers.title, papers.abstract,
            raw.payload -> 'categories', coalesce(raw.payload ->> 'comment', '')
        from (
            select *, row_number() over (partition by area order by md5(paper_id)) as place
            from marts.dim_papers
        ) as papers
        inner join raw.papers as raw
            on raw.paper_id = papers.paper_id and raw.version = papers.latest_version
        order by papers.area, papers.place
        """
    ).fetchall()

sample = [
    {
        "id": paper_id,
        "split": "dev" if place % 2 else "test",
        "categories": categories,
        "title": title,
        "abstract": abstract,
        "comment": comment,
    }
    for area, place, paper_id, title, abstract, categories, comment in rows
    if place <= PER_AREA.get(area, 0)
]
path = Path(__file__).with_name("papers.json")
path.write_text(json.dumps(sample, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
print(f"Saved {len(sample)} papers to {path}")
