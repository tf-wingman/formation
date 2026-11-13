create table if not exists records (
    kind text not null check (kind in ('projects', 'tasks', 'documents', 'files')),
    id text not null,
    value text not null check (json_valid(value)),
    primary key (kind, id)
);
create index if not exists records_project
    on records(kind, json_extract(value, '$.project_id'));
create index if not exists records_status
    on records(kind, json_extract(value, '$.status'));
