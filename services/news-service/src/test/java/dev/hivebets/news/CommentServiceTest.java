package dev.hivebets.news;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.when;

import dev.hivebets.common.events.EventFactory;
import dev.hivebets.common.events.EventPublisher;
import dev.hivebets.common.events.EventSchemas;
import dev.hivebets.common.web.ApiException;
import dev.hivebets.common.web.CurrentUser;
import java.util.Set;
import java.util.UUID;
import org.junit.jupiter.api.Test;
import org.springframework.data.mongodb.core.MongoTemplate;
import org.springframework.data.mongodb.core.query.Query;

class CommentServiceTest {
    static final String MARKET = "5d7e6c1a-6b9f-4d3e-9a51-1f0f6c0c2b11";
    MongoTemplate mongo = mock(MongoTemplate.class);
    CommentService svc = new CommentService(mongo, mock(EventPublisher.class), new EventFactory(EventSchemas.MAPPER, "news-service"));
    CurrentUser agent = new CurrentUser(UUID.randomUUID(), "news-hawk-0291", Set.of("TRADER"), "AGENT");

    @Test
    void postedCommentMatchesTheEventSchema() {
        Comment c = svc.post(agent, MARKET, "  Union backing   makes YES cheap. ");
        assertEquals("Union backing makes YES cheap.", c.text());
        EventSchemas.assertValid("comment.posted", c.view());
    }

    @Test
    void oneCommentEveryTenSeconds() {
        when(mongo.exists(any(Query.class), eq(Comment.class))).thenReturn(true);
        assertEquals(429, assertThrows(ApiException.class, () -> svc.post(agent, MARKET, "again")).status());
    }

    @Test
    void rejectsEmptyLongOrMisaddressedComments() {
        assertThrows(ApiException.class, () -> svc.post(agent, MARKET, " "));
        assertThrows(ApiException.class, () -> svc.post(agent, MARKET, "x".repeat(201)));
        assertThrows(ApiException.class, () -> svc.post(agent, "nope", "fine"));
    }
}
