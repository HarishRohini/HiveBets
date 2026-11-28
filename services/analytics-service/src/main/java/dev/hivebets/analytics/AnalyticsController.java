package dev.hivebets.analytics;

import dev.hivebets.common.web.CurrentUser;
import java.sql.Timestamp;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

/** Admin-only, read-only JSON over the gold marts. Column aliases are the camelCase names in docs/API.md. */
@RestController
@RequestMapping("/api/analytics")
public class AnalyticsController {
    private final MartRepository marts;

    public AnalyticsController(MartRepository marts) {
        this.marts = marts;
    }

    @GetMapping("/summary")
    public Map<String, Object> summary(CurrentUser user) {
        user.require("ADMIN");
        Timestamp asOf = marts.asOf();
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("asOf", asOf == null ? null : asOf.toInstant().toString());
        List<Map<String, Object>> s = marts.rows("daily_summary", """
                select coalesce(sum(markets_resolved), 0)::bigint as "marketsResolved",
                       coalesce(sum(trades), 0)::bigint as "trades",
                       coalesce(sum(volume_cents), 0)::bigint as "volumeCents",
                       coalesce(sum(sessions), 0)::bigint as "sessions",
                       coalesce(sum(orders), 0)::bigint as "orders"
                from analytics.daily_summary""");
        Map<String, Object> totals = s.isEmpty() ? Map.of() : s.get(0);
        for (String k : List.of("marketsResolved", "trades", "volumeCents", "sessions", "orders")) {
            Object v = totals.get(k);
            out.put(k, v == null ? 0L : ((Number) v).longValue());
        }
        // Phase 4 numbers: null until the world engine and the swarm have produced data.
        List<Map<String, Object>> a = marts.rows("agent_summary", """
                select avg_pricing_error_cents::float8 as "avgPricingErrorCents", reaction_seconds::float8 as "reactionSeconds",
                       reaction_samples::bigint as "reactionSamples", markets_measured::bigint as "marketsMeasured",
                       agents::bigint as agents, agents_retired::bigint as "agentsRetired"
                from analytics.agent_summary limit 1""");
        Map<String, Object> agent = a.isEmpty() ? Map.of() : a.get(0);
        out.put("avgPricingErrorCents", agent.get("avgPricingErrorCents"));
        out.put("reactionSeconds", agent.get("reactionSeconds"));
        out.put("agents", number(agent.get("agents")));
        out.put("agentsRetired", number(agent.get("agentsRetired")));
        return out;
    }

    private static long number(Object v) {
        return v == null ? 0L : ((Number) v).longValue();
    }

    @GetMapping("/markets")
    public List<Map<String, Object>> markets(CurrentUser user) {
        user.require("ADMIN");
        return marts.rows("market_activity", """
                select market_id as "marketId", question, kind, status,
                       volume_cents::bigint as "volumeCents", trades::bigint as trades, traders::bigint as traders,
                       avg_spread_cents::float8 as "avgSpreadCents", avg_depth_shares::float8 as "avgDepthShares"
                from analytics.market_activity order by volume_cents desc nulls last limit 500""");
    }

    /** Simulated markets that have truth ticks, best measured first (the efficiency chart's market picker). */
    @GetMapping("/efficiency")
    public List<Map<String, Object>> efficiencyMarkets(CurrentUser user) {
        user.require("ADMIN");
        return marts.rows("market_efficiency", """
                select market_id as "marketId", question, status, outcome, points::bigint as points,
                       mean_abs_error_cents::float8 as "meanAbsErrorCents", last_at as "lastAt"
                from analytics.market_efficiency
                order by (status = 'RESOLVED') desc, last_at desc nulls last limit 200""");
    }

    @GetMapping("/markets/{id}/efficiency")
    public Map<String, Object> efficiency(CurrentUser user, @PathVariable String id) {
        user.require("ADMIN");
        List<Map<String, Object>> m = marts.rows("market_efficiency", """
                select market_id as "marketId", question, status, outcome, mean_abs_error_cents::float8 as "meanAbsErrorCents"
                from analytics.market_efficiency where market_id = ?""", id);
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("marketId", id);
        if (m.isEmpty()) {
            out.put("available", false);
            out.put("reason", "No hidden-odds data for this market (only simulated markets run by the world engine have it).");
            out.put("points", List.of());
            return out;
        }
        out.putAll(m.get(0));
        out.put("available", true);
        out.put("points", marts.rows("price_vs_truth", """
                select extract(epoch from t)::bigint as t, price, truth::float8 as truth
                from analytics.price_vs_truth where market_id = ? order by t""", id));
        return out;
    }

    @GetMapping("/calibration")
    public List<Map<String, Object>> calibration(CurrentUser user) {
        user.require("ADMIN");
        return marts.rows("calibration", """
                select bucket::int as bucket, avg_price::float8 as "avgPrice", yes_rate::float8 as "yesRate", trades::bigint as trades
                from analytics.calibration order by bucket""");
    }

    @GetMapping("/personas")
    public List<Map<String, Object>> personas(CurrentUser user) {
        user.require("ADMIN");
        return marts.rows("persona_profit", """
                select persona, agents::bigint as agents, avg_profit_cents::float8 as "avgProfitCents", retired::bigint as retired
                from analytics.persona_profit order by avg_profit_cents desc""");
    }

    @GetMapping("/reaction")
    public Map<String, Object> reaction(CurrentUser user) {
        user.require("ADMIN");
        List<Map<String, Object>> byMarket = marts.rows("news_reaction", """
                select market_id as "marketId", count(*)::bigint as headlines, count(reaction_seconds)::bigint as samples,
                       (percentile_cont(0.5) within group (order by reaction_seconds))::float8 as "medianSeconds"
                from analytics.news_reaction group by market_id order by samples desc limit 100""");
        List<Map<String, Object>> all = marts.rows("news_reaction", """
                select (percentile_cont(0.5) within group (order by reaction_seconds))::float8 as "medianSeconds",
                       count(reaction_seconds)::bigint as samples
                from analytics.news_reaction""");
        Map<String, Object> out = new LinkedHashMap<>();
        Map<String, Object> total = all.isEmpty() ? Map.of() : all.get(0);
        out.put("medianSeconds", total.get("medianSeconds"));
        out.put("samples", number(total.get("samples")));
        out.put("byMarket", byMarket);
        return out;
    }

    @GetMapping("/funnel")
    public List<Map<String, Object>> funnel(CurrentUser user) {
        user.require("ADMIN");
        return marts.rows("session_funnel",
                "select step, sessions::bigint as sessions from analytics.session_funnel order by step_order");
    }

    @GetMapping("/web-vitals")
    public List<Map<String, Object>> webVitals(CurrentUser user) {
        user.require("ADMIN");
        return marts.rows("web_vitals",
                "select metric, page, p75::float8 as p75, samples::bigint as samples from analytics.web_vitals order by metric, page");
    }

    @GetMapping("/traders")
    public List<Map<String, Object>> traders(CurrentUser user) {
        user.require("ADMIN");
        return marts.rows("trader_profit", """
                select user_id as "userId", username, account_type as "accountType",
                       profit_cents::bigint as "profitCents", trades::bigint as trades, volume_cents::bigint as "volumeCents"
                from analytics.trader_profit order by profit_cents desc nulls last limit 500""");
    }
}
