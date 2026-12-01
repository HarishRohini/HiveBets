package dev.hivebets.news;

import dev.hivebets.common.events.Backoff;
import dev.hivebets.common.events.EventFactory;
import dev.hivebets.common.events.EventPublisher;
import dev.hivebets.common.events.EventTypes;
import dev.hivebets.common.web.ApiException;
import dev.hivebets.common.web.CurrentUser;
import java.time.Duration;
import java.time.Instant;
import java.util.List;
import java.util.UUID;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.data.domain.Sort;
import org.springframework.data.mongodb.core.MongoTemplate;
import org.springframework.data.mongodb.core.query.Criteria;
import org.springframework.data.mongodb.core.query.Query;
import org.springframework.data.mongodb.core.query.Update;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Service;

/** Public trade comments. Agents read them like weak headlines; humans see them on the market page. */
@Service
public class CommentService {
    private static final Logger log = LoggerFactory.getLogger(CommentService.class);
    static final int MAX_LENGTH = 200;
    static final Duration MIN_GAP = Duration.ofSeconds(10);

    private final MongoTemplate mongo;
    private final EventPublisher publisher;
    private final EventFactory events;
    private final Backoff backoff = new Backoff(200, 10_000);

    public CommentService(MongoTemplate mongo, EventPublisher publisher, EventFactory events) {
        this.mongo = mongo;
        this.publisher = publisher;
        this.events = events;
    }

    public Comment post(CurrentUser user, String marketId, String text) {
        String t = text == null ? "" : text.strip().replaceAll("\\s+", " ");
        if (t.isEmpty() || t.length() > MAX_LENGTH) throw ApiException.validation("A comment of up to " + MAX_LENGTH + " characters is required.");
        try {
            UUID.fromString(marketId == null ? "" : marketId);
        } catch (IllegalArgumentException e) {
            throw ApiException.validation("marketId is not a valid id.");
        }
        boolean recent = mongo.exists(new Query(Criteria.where("userId").is(user.id().toString())
                .and("postedAt").gte(Instant.now().minus(MIN_GAP))), Comment.class);
        if (recent) throw new ApiException(429, "RATE_LIMITED", "One comment every 10 seconds, please.");
        Comment c = new Comment(UUID.randomUUID().toString(), marketId, user.id().toString(), user.username(),
                user.accountType() == null ? "HUMAN" : user.accountType(), t, Instant.now(), false, EventFactory.currentTraceparent());
        mongo.insert(c);
        relay();
        return c;
    }

    public List<Comment> list(String marketId, int limit) {
        Query q = new Query();
        if (marketId != null && !marketId.isBlank()) q.addCriteria(Criteria.where("marketId").is(marketId));
        q.with(Sort.by(Sort.Direction.DESC, "postedAt")).limit(Math.min(Math.max(limit, 1), 200));
        return mongo.find(q, Comment.class);
    }

    @Scheduled(fixedDelay = 500)
    public synchronized void relay() {
        if (!backoff.ready()) return;
        try {
            List<Comment> pending = mongo.find(new Query(Criteria.where("published").is(false))
                    .with(Sort.by("postedAt")).limit(100), Comment.class);
            if (pending.isEmpty()) return;
            publisher.publishAll(pending.stream().map(c -> new EventPublisher.Outgoing(EventTypes.COMMENT_POSTED,
                    events.toJson(events.envelope(EventTypes.COMMENT_POSTED, c.marketId(), c.view())), c.traceparent())).toList());
            mongo.updateMulti(new Query(Criteria.where("_id").in(pending.stream().map(Comment::id).toList())),
                    new Update().set("published", true), Comment.class);
            backoff.succeeded();
        } catch (RuntimeException e) {
            long wait = backoff.failed();
            if (backoff.failures() <= 3 || backoff.failures() % 20 == 0) {
                log.warn("comment relay failed ({} in a row), next try in {} ms: {}", backoff.failures(), wait, e.toString());
            }
        }
    }
}
