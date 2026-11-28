-- How far the crowd's price was from the hidden true odds, per simulated market:
-- mean |price - 100 x truth| over the 10-second points where the market had traded.
select
    p.market_id,
    m.question,
    m.status,
    m.outcome,
    count(*)::bigint                                                         as points,
    count(p.price)::bigint                                                   as priced_points,
    round(avg(abs(p.price - 100 * p.truth)) filter (where p.price is not null), 2) as mean_abs_error_cents,
    min(p.t)                                                                 as first_at,
    max(p.t)                                                                 as last_at
from {{ ref('price_vs_truth') }} p
join {{ ref('markets') }} m using (market_id)
group by 1, 2, 3, 4
