package dev.hivebets.realtime;

import java.time.Duration;
import java.time.Instant;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.http.client.SimpleClientHttpRequestFactory;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;
import org.springframework.web.client.RestClient;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.ObjectMapper;

/**
 * Redis holds only disposable copies. If it comes back empty (first start, restart without
 * persistence, flush), live state is rebuilt from trading-service's snapshot of Postgres, then
 * events keep it current. Checked at start-up and every 30 seconds.
 */
@Component
public class Rebuilder {
    private static final Logger log = LoggerFactory.getLogger(Rebuilder.class);
    static final String MARKER = "realtime:built";
    private final StringRedisTemplate redis;
    private final LiveState state;
    private final ObjectMapper mapper;
    private final RestClient trading;

    public Rebuilder(StringRedisTemplate redis, LiveState state, ObjectMapper mapper,
                     @Value("${hivebets.trading-url}") String tradingUrl) {
        this.redis = redis;
        this.state = state;
        this.mapper = mapper;
        SimpleClientHttpRequestFactory f = new SimpleClientHttpRequestFactory();
        f.setConnectTimeout(Duration.ofSeconds(3));
        f.setReadTimeout(Duration.ofSeconds(30));
        this.trading = RestClient.builder().baseUrl(tradingUrl).requestFactory(f).build();
    }

    @Scheduled(initialDelay = 3_000, fixedDelay = 30_000)
    public void checkAndRebuild() {
        try {
            if (Boolean.TRUE.equals(redis.hasKey(MARKER))) return;
            rebuild();
        } catch (RuntimeException e) {
            log.warn("live state rebuild failed, will retry: {}", e.toString());
        }
    }

    void rebuild() {
        long started = System.currentTimeMillis();
        JsonNode snap = mapper.readTree(trading.get().uri("/internal/snapshot").retrieve().body(String.class));
        Instant asOf = Instant.parse(snap.path("asOf").asString());
        int markets = 0, wallets = 0;
        for (JsonNode m : snap.path("markets")) {
            state.restoreMarket(m.path("market"), m.path("book"), m.path("trades"), asOf);
            markets++;
        }
        for (JsonNode w : snap.path("wallets")) {
            state.wallet(w);
            wallets++;
        }
        redis.opsForValue().set(MARKER, asOf.toString());
        log.info("rebuilt live state from trading-service: {} markets, {} wallets in {} ms", markets, wallets,
                System.currentTimeMillis() - started);
    }
}
