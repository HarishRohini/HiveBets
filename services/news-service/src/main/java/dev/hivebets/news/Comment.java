package dev.hivebets.news;

import java.time.Instant;
import org.springframework.data.annotation.Id;
import org.springframework.data.mongodb.core.index.CompoundIndex;
import org.springframework.data.mongodb.core.index.CompoundIndexes;
import org.springframework.data.mongodb.core.index.Indexed;
import org.springframework.data.mongodb.core.mapping.Document;

/** A trader's public one-line comment on a market. {@code published} is the outbox flag, as for headlines. */
@Document("comments")
@CompoundIndexes({
        @CompoundIndex(name = "market_time", def = "{'marketId': 1, 'postedAt': -1}"),
        @CompoundIndex(name = "user_time", def = "{'userId': 1, 'postedAt': -1}")})
public record Comment(
        @Id String id,
        String marketId,
        String userId,
        String username,
        String accountType,
        String text,
        Instant postedAt,
        @Indexed boolean published,
        String traceparent) {

    public record View(String id, String marketId, String userId, String username, String accountType, String text, Instant postedAt) {}

    public View view() {
        return new View(id, marketId, userId, username, accountType, text, postedAt);
    }
}
