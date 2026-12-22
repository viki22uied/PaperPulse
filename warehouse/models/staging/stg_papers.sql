select
    source,
    paper_id,
    version,
    payload ->> 'title' as title,
    payload ->> 'abstract' as abstract,
    coalesce(payload -> 'authors', '[]'::jsonb) as authors,
    payload -> 'categories' as categories,
    payload -> 'categories' ->> 0 as primary_category,
    (payload ->> 'published')::timestamptz as published_at,
    (payload ->> 'updated')::timestamptz as updated_at,
    payload ->> 'url' as url,
    payload ->> 'pdf_url' as pdf_url,
    payload ->> 'journal_ref' as journal_ref,
    first_seen_at,
    last_seen_at
from {{ source('raw', 'papers') }}
