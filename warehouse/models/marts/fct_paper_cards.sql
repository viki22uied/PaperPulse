-- One row per paper: how much usable information its latest version states.
-- The score is the number of ingredients found, out of four.
with scored as (
    select
        cards.*,
        found.score,
        found.detail_count,
        found.missing
    from {{ ref('stg_cards') }} as cards
    cross join lateral (
        select
            count(*) filter (where jsonb_array_length(value) > 0)::integer as score,
            sum(jsonb_array_length(value))::integer as detail_count,
            coalesce(
                array_agg(key order by key) filter (where jsonb_array_length(value) = 0),
                '{}'
            ) as missing
        from jsonb_each(cards.ingredients)
    ) as found
)

select
    papers.paper_key,
    scored.kind,
    scored.claim,
    scored.ingredients,
    scored.score,
    scored.detail_count,
    case
        when scored.score >= 3 then 'strong'
        when scored.score = 2 then 'partial'
        else 'vague'
    end as strength,
    scored.missing,
    scored.extractor_version,
    papers.published_at
from scored
inner join {{ ref('dim_papers') }} as papers
    on papers.source = scored.source
    and papers.paper_id = scored.paper_id
    and papers.latest_version = scored.version
