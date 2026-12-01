-- Which personas make money? Latest profit per AI trader (from wallet.changed), averaged by
-- persona, with how many of each persona went broke and retired.
with latest as (
    select * from {{ ref('wallets') }} where account_type = 'AGENT'
    qualify row_number() over (partition by user_id order by changed_at desc) = 1
),
profits as (
    select coalesce(a.persona, regexp_replace(l.username, '-[^-]*$', '')) as persona, l.profit_cents
    from latest l left join {{ ref('agents') }} a on a.username = l.username
),
counts as (
    select persona, count(*) as agents, count(retired_at) as retired from {{ ref('agents') }} group by 1
)
select
    coalesce(c.persona, p.persona)                    as persona,
    coalesce(c.agents, p.agents_with_wallets, 0)::bigint as agents,
    coalesce(p.avg_profit_cents, 0)::double           as avg_profit_cents,
    coalesce(c.retired, 0)::bigint                    as retired
from counts c
full outer join (
    select persona, count(*) as agents_with_wallets, round(avg(profit_cents), 2) as avg_profit_cents
    from profits group by 1
) p on c.persona = p.persona
where coalesce(c.persona, p.persona) is not null
