-- One row per paper per topic. Two categories can share a topic name, so this
-- groups them. Categories we do not track are left out.
select
    papers.paper_key,
    seed.topic,
    min(seed.area) as area,
    bool_or(category.position = 1) as is_primary
from {{ ref('dim_papers') }} as papers
inner join {{ ref('stg_papers') }} as versions
    on versions.source = papers.source
    and versions.paper_id = papers.paper_id
    and versions.version = papers.latest_version
cross join lateral jsonb_array_elements_text(versions.categories)
    with ordinality as category (code, position)
inner join {{ ref('arxiv_categories') }} as seed on seed.category = category.code
group by papers.paper_key, seed.topic
