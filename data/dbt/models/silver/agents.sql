-- One row per AI trader: persona, when it joined, and whether it retired (went broke).
-- Agents seen only in wallet.changed (account type AGENT) are included too; their persona is the
-- username without its trailing number (news-hawk-0291 -> news-hawk).
with created as (
    select payload->>'username' as username, payload->>'persona' as persona,
           min(coalesce(try_cast(payload->>'ts' as timestamptz), occurred_at)) as created_at
    from {{ dedup('agent.created') }} group by 1, 2
),
retired as (
    select payload->>'username' as username,
           any_value(payload->>'persona') as persona,
           any_value(payload->>'reason') as reason,
           max(try_cast(payload->>'marketsTraded' as bigint)) as markets_traded,
           max(try_cast(payload->>'sessions' as bigint)) as sessions,
           min(coalesce(try_cast(payload->>'ts' as timestamptz), occurred_at)) as retired_at
    from {{ dedup('agent.retired') }} group by 1
),
wallet_agents as (
    select distinct username from {{ ref('wallets') }} where account_type = 'AGENT' and username is not null
),
names as (
    select username from created union select username from retired union select username from wallet_agents
)
select
    n.username,
    coalesce(c.persona, r.persona, regexp_replace(n.username, '-[^-]*$', '')) as persona,
    c.created_at,
    r.retired_at,
    r.reason          as retired_reason,
    r.markets_traded  as markets_traded_at_retirement,
    r.sessions        as sessions_at_retirement
from names n
left join created c using (username)
left join retired r using (username)
where n.username is not null
