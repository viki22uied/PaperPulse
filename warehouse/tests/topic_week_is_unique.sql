select topic, week_start
from {{ ref('agg_topic_weekly') }}
group by 1, 2
having count(*) > 1
