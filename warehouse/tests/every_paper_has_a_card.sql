select papers.paper_key
from {{ ref('dim_papers') }} as papers
left join {{ ref('fct_paper_cards') }} as cards using (paper_key)
where cards.paper_key is null
