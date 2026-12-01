package dev.hivebets.gateway;

import com.networknt.schema.Schema;
import com.networknt.schema.SchemaRegistry;
import com.networknt.schema.SpecificationVersion;
import dev.hivebets.common.events.EventFactory;
import dev.hivebets.common.events.EventPublisher;
import dev.hivebets.common.events.EventTypes;
import java.io.IOException;
import java.io.InputStream;
import java.io.UncheckedIOException;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RestController;
import reactor.core.publisher.Mono;
import reactor.core.scheduler.Schedulers;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.ObjectMapper;

/**
 * POST /api/engine/events (ENGINE role only, see AccessRules): the world engine's hidden
 * probabilities and the swarm's agent lifecycle and trajectories. These producers are Python and
 * outside the Java contract tests, so every payload is checked against its JSON Schema here.
 */
@RestController
public class EngineEventsController {
    static final Set<String> TYPES = Set.of(EventTypes.TRUTH_TICK, EventTypes.AGENT_CREATED, EventTypes.AGENT_RETIRED,
            EventTypes.AGENT_STEP);
    static final int MAX_BATCH = 500;

    private final EventPublisher publisher;
    private final EventFactory events;
    private final ObjectMapper mapper;
    private final Map<String, Schema> schemas = new HashMap<>();

    public EngineEventsController(EventPublisher publisher, EventFactory events, ObjectMapper mapper) {
        this.publisher = publisher;
        this.events = events;
        this.mapper = mapper;
        SchemaRegistry registry = SchemaRegistry.withDefaultDialect(SpecificationVersion.DRAFT_2020_12);
        for (String type : TYPES) {
            try (InputStream in = getClass().getResourceAsStream("/events/schemas/" + type + ".schema.json")) {
                schemas.put(type, registry.getSchema(mapper.readTree(in).toString()));
            } catch (IOException e) {
                throw new UncheckedIOException(e);
            }
        }
    }

    public record EngineEvent(String type, String key, JsonNode payload) {}
    public record Batch(List<EngineEvent> events) {}

    /** Validates a batch; returns the problems (empty when every event is acceptable). */
    List<String> problems(Batch batch) {
        List<String> out = new ArrayList<>();
        if (batch == null || batch.events() == null || batch.events().isEmpty()) return List.of("events is required");
        if (batch.events().size() > MAX_BATCH) return List.of("at most " + MAX_BATCH + " events per call");
        for (int i = 0; i < batch.events().size(); i++) {
            EngineEvent e = batch.events().get(i);
            if (e == null || !TYPES.contains(e.type())) {
                out.add("events[" + i + "].type must be one of " + TYPES);
                continue;
            }
            if (e.payload() == null || !e.payload().isObject()) {
                out.add("events[" + i + "].payload must be an object");
                continue;
            }
            for (var err : schemas.get(e.type()).validate(e.payload())) {
                out.add("events[" + i + "] (" + e.type() + "): " + err.getMessage());
                if (out.size() > 20) return out;
            }
        }
        return out;
    }

    @PostMapping("/api/engine/events")
    public Mono<ResponseEntity<Map<String, Object>>> ingest(@RequestBody Batch batch) {
        List<String> problems = problems(batch);
        if (!problems.isEmpty()) {
            return Mono.just(ResponseEntity.badRequest().body(Map.of("error", "VALIDATION", "message",
                    "Some events do not match their schema.", "problems", problems)));
        }
        List<EventPublisher.Outgoing> out = batch.events().stream().map(e -> new EventPublisher.Outgoing(e.type(),
                events.toJson(events.envelope(e.type(), e.key(), e.payload())), EventFactory.currentTraceparent())).toList();
        return Mono.fromRunnable(() -> publisher.publishAll(out))
                .subscribeOn(Schedulers.boundedElastic())
                .thenReturn(ResponseEntity.status(HttpStatus.ACCEPTED).<Map<String, Object>>body(Map.of("accepted", out.size())));
    }
}
