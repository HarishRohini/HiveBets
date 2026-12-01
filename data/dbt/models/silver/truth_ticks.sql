-- truth.tick: the world engine's hidden probability for a simulated market (never shown to traders).
select
    coalesce(payload->>'marketId', event_key)                         as market_id,
    cast(payload->>'probability' as double)                           as probability,
    coalesce(try_cast(payload->>'ts' as timestamptz), occurred_at)    as tick_at,
    event_id
from {{ dedup('truth.tick') }}
