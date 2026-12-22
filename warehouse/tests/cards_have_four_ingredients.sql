-- The score only means "out of four" if every card checks four things.
select source, paper_id, version
from {{ ref('stg_cards') }}
where (select count(*) from jsonb_object_keys(ingredients)) <> 4
