-- Newest extractor version only. extracted_at breaks ties, so versions do not
-- have to sort as numbers.
select distinct on (source, paper_id, version)
    source,
    paper_id,
    version,
    extractor_version,
    kind,
    nullif(claim, '') as claim,
    ingredients,
    extracted_at
from {{ source('raw', 'cards') }}
order by source, paper_id, version, extracted_at desc
