-- Are prices honest? Trades in resolved simulated markets, grouped into price deciles
-- (0-9c, 10-19c, ... 90-99c), against how often YES actually happened.
select
    least(floor(t.price / 10), 9)::integer                     as bucket,
    round(avg(t.price), 2)                                      as avg_price,
    round(avg(case when m.outcome = 'YES' then 1.0 else 0.0 end), 4) as yes_rate,
    count(*)::bigint                                            as trades
from {{ ref('trades') }} t
join {{ ref('markets') }} m using (market_id)
where m.kind = 'SIMULATED' and m.outcome in ('YES', 'NO')
group by 1
