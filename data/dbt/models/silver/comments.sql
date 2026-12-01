-- comment.posted: one-line public comments on a market (humans and agents).
select
    payload->>'id'                                                   as comment_id,
    coalesce(payload->>'marketId', event_key)                        as market_id,
    payload->>'userId'                                               as user_id,
    payload->>'username'                                             as username,
    payload->>'accountType'                                          as account_type,
    payload->>'text'                                                 as text,
    coalesce(try_cast(payload->>'postedAt' as timestamptz), occurred_at) as posted_at,
    event_id
from {{ dedup('comment.posted') }}
