-- agent.step: one UI step of an AI trader's browser session. The page snapshot stays in bronze
-- (it is the Phase 6 training text); silver keeps what analytics needs.
select
    payload->>'username'                                             as username,
    payload->>'persona'                                              as persona,
    payload->>'sessionId'                                            as session_id,
    cast(payload->>'step' as integer)                                as step,
    payload->>'goal'                                                 as goal,
    payload->'action'->>'kind'                                       as action_kind,
    payload->'action'->>'target'                                     as action_target,
    cast(payload->'result'->>'ok' as boolean)                        as ok,
    try_cast(payload->'result'->>'ms' as bigint)                     as ms,
    coalesce(try_cast(payload->>'ts' as timestamptz), occurred_at)   as step_at,
    event_id
from {{ dedup('agent.step') }}
