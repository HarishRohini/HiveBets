package dev.hivebets.analytics;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.when;

import dev.hivebets.common.web.ApiException;
import dev.hivebets.common.web.CurrentUser;
import java.util.Map;
import java.util.Set;
import java.util.UUID;
import org.junit.jupiter.api.Test;

class AnalyticsControllerTest {
    private final MartRepository marts = mock(MartRepository.class);
    private final AnalyticsController controller = new AnalyticsController(marts);
    private final CurrentUser admin = new CurrentUser(UUID.randomUUID(), "admin", Set.of("ADMIN", "TRADER"), "HUMAN");
    private final CurrentUser trader = new CurrentUser(UUID.randomUUID(), "t", Set.of("TRADER"), "HUMAN");

    @Test
    void tradersAreRefused() {
        ApiException e = assertThrows(ApiException.class, () -> controller.funnel(trader));
        assertEquals(403, e.status());
        assertThrows(ApiException.class, () -> controller.summary(trader));
    }

    @Test
    void summaryIsZerosBeforeFirstRun() {
        when(marts.rows(anyString(), anyString())).thenReturn(java.util.List.of());
        Map<String, Object> s = controller.summary(admin);
        assertEquals(null, s.get("asOf"));
        assertEquals(0L, s.get("trades"));
        assertEquals(0L, s.get("volumeCents"));
    }

    @Test
    void efficiencyIsUnavailableForMarketsWithoutTruth() {
        when(marts.rows(anyString(), anyString(), org.mockito.ArgumentMatchers.any())).thenReturn(java.util.List.of());
        Map<String, Object> e = controller.efficiency(admin, "m1");
        assertEquals(false, e.get("available"));
        assertTrue(((java.util.List<?>) e.get("points")).isEmpty());
        assertTrue(controller.markets(admin).isEmpty());
    }

    @Test
    void efficiencyCombinesSummaryAndPoints() {
        when(marts.rows(org.mockito.ArgumentMatchers.eq("market_efficiency"), anyString(), org.mockito.ArgumentMatchers.any()))
                .thenReturn(java.util.List.of(Map.of("marketId", "m1", "question", "Q?", "meanAbsErrorCents", 3.2)));
        when(marts.rows(org.mockito.ArgumentMatchers.eq("price_vs_truth"), anyString(), org.mockito.ArgumentMatchers.any()))
                .thenReturn(java.util.List.of(Map.of("t", 1L, "price", 50, "truth", 0.52)));
        Map<String, Object> e = controller.efficiency(admin, "m1");
        assertEquals(true, e.get("available"));
        assertEquals(3.2, e.get("meanAbsErrorCents"));
        assertEquals(1, ((java.util.List<?>) e.get("points")).size());
    }

    @Test
    void phaseFourSummaryFieldsAreNullBeforeAgentData() {
        when(marts.rows(anyString(), anyString())).thenReturn(java.util.List.of());
        Map<String, Object> s = controller.summary(admin);
        assertTrue(s.containsKey("avgPricingErrorCents"));
        assertEquals(null, s.get("avgPricingErrorCents"));
        assertEquals(0L, s.get("agents"));
    }

    @Test
    void reactionAndPersonasAreEmptyBeforeData() {
        when(marts.rows(anyString(), anyString())).thenReturn(java.util.List.of());
        assertEquals(0L, controller.reaction(admin).get("samples"));
        assertTrue(controller.personas(admin).isEmpty());
        assertTrue(controller.calibration(admin).isEmpty());
        assertThrows(ApiException.class, () -> controller.personas(trader));
    }
}
