-- News-to-price reaction, per synthetic headline: seconds from publication until the first trade
-- whose price differs by at least 2c from the last trade before the headline (either direction),
-- within 5 minutes. Before a market's first trade its price is taken as 50c (where every market,
-- and every agent's belief, starts). Null when the price did not move that much in time.
with h as (
    select hl.headline_id, hl.market_id, hl.published_at
    from {{ ref('headlines') }} hl
    join {{ ref('markets') }} m using (market_id)
    where hl.source = 'synthetic' and m.kind = 'SIMULATED'
),
before as (
    select h.*, coalesce(t.price, 50) as price_before
    from h asof left join {{ ref('trades') }} t on h.market_id = t.market_id and h.published_at >= t.executed_at
),
moved as (
    select b.headline_id,
           min(t.executed_at) as reacted_at
    from before b
    join {{ ref('trades') }} t
      on t.market_id = b.market_id
     and t.executed_at > b.published_at
     and t.executed_at <= b.published_at + interval 5 minute
     and abs(t.price - b.price_before) >= 2
    group by 1
)
select
    b.headline_id,
    b.market_id,
    b.published_at,
    b.price_before::integer                                                   as price_before,
    m.reacted_at,
    round(epoch(m.reacted_at) - epoch(b.published_at), 2)                     as reaction_seconds
from before b
left join moved m using (headline_id)
