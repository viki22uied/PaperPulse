select
    run_id,
    area,
    window_start,
    window_end,
    status,
    started_at,
    finished_at,
    extract(epoch from finished_at - started_at)::numeric(12, 1) as duration_seconds,
    rows_fetched,
    rows_new,
    rows_rejected,
    truncated,
    error
from {{ source('raw', 'load_runs') }}
