-- Market price against the world engine's hidden probability for each simulated market, in
-- 10-second steps from the first truth tick to the last. Both series are carried forward from
-- their latest value at or before each step (price stays null until the first trade).
with sim as (
    select market_id from {{ ref('markets') }} where kind = 'SIMULATED'
),
ticks as (
    select t.market_id, t.tick_at, t.probability from {{ ref('truth_ticks') }} t join sim using (market_id)
),
span as (
    select market_id, time_bucket(interval 10 second, min(tick_at)) as t0, max(tick_at) as t1
    from ticks group by 1
),
grid as (
    select market_id, unnest(generate_series(t0, t1, interval 10 second)) as t from span
),
trades as (
    select market_id, executed_at, price from {{ ref('trades') }}
),
with_truth as (
    select g.market_id, g.t, tk.probability
    from grid g asof left join ticks tk on g.market_id = tk.market_id and g.t >= tk.tick_at
)
select
    w.market_id,
    w.t,
    tr.price::integer                       as price,
    round(w.probability, 4)                 as truth
from with_truth w
asof left join trades tr on w.market_id = tr.market_id and w.t >= tr.executed_at
where w.probability is not null
