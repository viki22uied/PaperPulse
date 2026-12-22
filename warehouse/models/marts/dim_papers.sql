-- One row per paper: its latest version.
with ranked as (
    select
        *,
        row_number() over (partition by source, paper_id order by version desc) as rn,
        min(published_at) over (partition by source, paper_id) as first_published_at
    from {{ ref('stg_papers') }}
)

select
    ranked.source || ':' || ranked.paper_id as paper_key,
    ranked.source,
    ranked.paper_id,
    ranked.version as latest_version,
    ranked.title,
    ranked.abstract,
    jsonb_array_length(ranked.authors) as author_count,
    ranked.primary_category,
    -- A paper cross-listed into our areas can have a primary category outside them.
    coalesce(seed.area, 'other') as area,
    ranked.first_published_at as published_at,
    ranked.journal_ref is not null as is_journal_published,
    ranked.url,
    ranked.pdf_url,
    ranked.first_seen_at
from ranked
left join {{ ref('arxiv_categories') }} as seed on seed.category = ranked.primary_category
where ranked.rn = 1
