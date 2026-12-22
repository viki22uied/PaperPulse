-- Papers worth opening: at least two of four ingredients stated. Ranked inside
-- each area, because the three kinds of card are not comparable to each other.
-- Many papers tie on score, so the one that states more details goes first.
select
    papers.area,
    row_number() over (
        partition by papers.area
        order by cards.score desc, cards.detail_count desc, papers.published_at desc, papers.paper_key
    )::integer as area_rank,
    papers.paper_key,
    papers.title,
    cards.claim,
    cards.kind,
    cards.score,
    cards.detail_count,
    cards.strength,
    cards.ingredients,
    cards.missing,
    papers.url,
    papers.published_at
from {{ ref('fct_paper_cards') }} as cards
inner join {{ ref('dim_papers') }} as papers using (paper_key)
where cards.score >= 2
