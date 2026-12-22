-- arXiv dates can sit slightly ahead of our clock, so allow two days.
select paper_key, published_at
from {{ ref('dim_papers') }}
where published_at > now() + interval '2 days'
