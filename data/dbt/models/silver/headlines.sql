-- news.published: every headline shown to traders (synthetic, real or manual).
select
    payload->>'id'                                                      as headline_id,
    nullif(payload->>'marketId', '')                                    as market_id,
    payload->>'source'                                                  as source,
    payload->>'text'                                                    as text,
    coalesce(try_cast(payload->>'publishedAt' as timestamptz), occurred_at) as published_at,
    event_id
from {{ dedup('news.published') }}
