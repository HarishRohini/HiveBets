-- Headline numbers that need the world engine and the swarm (one row).
select
    (select round(avg(mean_abs_error_cents), 2) from {{ ref('market_efficiency') }}
      where mean_abs_error_cents is not null)                                             as avg_pricing_error_cents,
    (select round(median(reaction_seconds), 2) from {{ ref('news_reaction') }})           as reaction_seconds,
    (select count(reaction_seconds) from {{ ref('news_reaction') }})::bigint              as reaction_samples,
    (select count(*) from {{ ref('market_efficiency') }}
      where mean_abs_error_cents is not null)::bigint                                     as markets_measured,
    (select count(*) from {{ ref('agents') }})::bigint                                    as agents,
    (select count(retired_at) from {{ ref('agents') }})::bigint                           as agents_retired
