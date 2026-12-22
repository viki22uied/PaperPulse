-- Raw layer. Python only writes here; dbt builds everything else from it.
create schema if not exists raw;

create table if not exists raw.load_runs (
    run_id        bigint generated always as identity primary key,
    area          text not null,
    window_start  date not null,
    window_end    date not null,
    status        text not null default 'running'
                  check (status in ('running', 'success', 'failed')),
    started_at    timestamptz not null default now(),
    finished_at   timestamptz,
    rows_fetched  integer,
    rows_new      integer,
    rows_rejected integer,
    truncated     boolean not null default false,
    error         text
);

-- One row per paper version. Reloading the same version never duplicates it.
create table if not exists raw.papers (
    source        text not null,
    paper_id      text not null,
    version       integer not null,
    payload       jsonb not null,
    first_seen_at timestamptz not null default now(),
    last_seen_at  timestamptz not null default now(),
    first_run_id  bigint not null references raw.load_runs (run_id),
    last_run_id   bigint not null references raw.load_runs (run_id),
    primary key (source, paper_id, version)
);

create table if not exists raw.cards (
    source            text not null,
    paper_id          text not null,
    version           integer not null,
    extractor_version text not null,
    kind              text not null,
    claim             text not null,
    ingredients       jsonb not null,
    extracted_at      timestamptz not null default now(),
    primary key (source, paper_id, version, extractor_version),
    foreign key (source, paper_id, version)
        references raw.papers (source, paper_id, version)
);

-- Records that failed validation, kept with the reason so they can be checked.
create table if not exists raw.rejected_papers (
    run_id      bigint not null references raw.load_runs (run_id),
    reason      text not null,
    payload     jsonb not null,
    rejected_at timestamptz not null default now()
);
