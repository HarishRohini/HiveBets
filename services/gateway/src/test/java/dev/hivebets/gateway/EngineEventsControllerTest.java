package dev.hivebets.gateway;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.mock;

import dev.hivebets.common.events.EventFactory;
import dev.hivebets.common.events.EventPublisher;
import dev.hivebets.common.events.EventSchemas;
import java.util.List;
import java.util.Set;
import org.junit.jupiter.api.Test;
import org.springframework.http.HttpMethod;

class EngineEventsControllerTest {
    EngineEventsController c = new EngineEventsController(mock(EventPublisher.class),
            new EventFactory(EventSchemas.MAPPER, "gateway"), EventSchemas.MAPPER);

    EngineEventsController.EngineEvent ev(String type) {
        return new EngineEventsController.EngineEvent(type, "k", EventSchemas.example(type));
    }

    @Test
    void schemaExamplesAreAccepted() {
        var batch = new EngineEventsController.Batch(List.of(ev("truth.tick"), ev("agent.created"), ev("agent.retired"), ev("agent.step")));
        assertEquals(List.of(), c.problems(batch));
    }

    @Test
    void badPayloadsAndTypesAreRejected() {
        var tick = (tools.jackson.databind.node.ObjectNode) EventSchemas.example("truth.tick");
        tick.put("probability", 1.7);
        var batch = new EngineEventsController.Batch(List.of(
                new EngineEventsController.EngineEvent("truth.tick", "k", tick),
                new EngineEventsController.EngineEvent("trade.executed", "k", EventSchemas.example("trade.executed"))));
        List<String> p = c.problems(batch);
        assertEquals(2, p.size(), p.toString());
    }

    @Test
    void onlyTheEngineRoleMayPost() {
        var need = AccessRules.need(HttpMethod.POST, "/api/engine/events");
        assertFalse(AccessRules.allows(need, Set.of("ADMIN", "TRADER")));
        assertTrue(AccessRules.allows(need, Set.of("ENGINE")));
    }
}
