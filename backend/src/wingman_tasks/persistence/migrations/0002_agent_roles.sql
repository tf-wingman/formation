-- Preserve historical actors and evidence. Changed unfinished assignments require
-- explicit human reassignment; revoke leases so old executors cannot keep writing.
update records
set value = json_insert(
    json_set(value,
        '$.role', case json_extract(value, '$.role')
            when 'ProductMaster' then 'ProductManager'
            when 'TechMaster' then 'TechnicalManager'
            when 'CorporateFixer' then 'Operator'
            when 'Seeker' then 'Worker'
            when 'Hunter' then 'Worker'
            else json_extract(value, '$.role') end,
        '$.version', json_extract(value, '$.version') + 1,
        '$.updated_at', cast(strftime('%s', 'now') as real),
        '$.status', case when json_extract(value, '$.status') in ('done', 'canceled')
            then json_extract(value, '$.status') else 'blocked' end,
        '$.assignee', case when json_extract(value, '$.status') in ('done', 'canceled')
            then json_extract(value, '$.assignee') else 'human' end,
        '$.reviewer', case when json_extract(value, '$.status') in ('done', 'canceled')
            then json_extract(value, '$.reviewer') else null end,
        '$.lease', null,
        '$.lease_generation', coalesce(json_extract(value, '$.lease_generation'), 0) + 1),
    '$.history[#]', json_object(
        'id', lower(hex(randomblob(16))),
        'version', json_extract(value, '$.version') + 1,
        'actor', 'System@formation',
        'action', 'roles_migrated',
        'at', cast(strftime('%s', 'now') as real),
        'details', json_object('previous_role', json_extract(value, '$.role'),
            'reason', 'Agent lineup changed; unfinished work requires explicit reassignment',
            'lease_revoked', json('true'))))
where kind = 'tasks' and (
    json_extract(value, '$.role') in ('ProductMaster', 'TechMaster', 'CorporateFixer', 'Seeker', 'Hunter')
    or substr(json_extract(value, '$.assignee'), 1, instr(json_extract(value, '$.assignee'), '@') - 1)
        in ('Butler', 'ProductMaster', 'TechMaster', 'CorporateFixer', 'Seeker', 'Hunter', 'Ego', 'Minion')
    or substr(json_extract(value, '$.reviewer'), 1, instr(json_extract(value, '$.reviewer'), '@') - 1)
        in ('Butler', 'ProductMaster', 'TechMaster', 'CorporateFixer', 'Seeker', 'Hunter', 'Ego', 'Minion'));
