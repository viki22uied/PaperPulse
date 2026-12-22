-- Papers per topic per week, and how many carry strong information.
select
    topics.topic,
    topics.area,
    date_trunc('week', cards.published_at at time zone 'UTC')::date as week_start,
    count(*)::integer as papers,
    count(*) filter (where cards.strength = 'strong')::integer as strong_papers,
    round(avg(cards.score), 2) as avg_score
from {{ ref('bridge_paper_topics') }} as topics
inner join {{ ref('fct_paper_cards') }} as cards using (paper_key)
group by 1, 2, 3
