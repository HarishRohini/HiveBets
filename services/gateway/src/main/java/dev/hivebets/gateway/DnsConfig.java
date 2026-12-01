package dev.hivebets.gateway;

import io.netty.resolver.DefaultAddressResolverGroup;
import java.security.Security;
import org.springframework.cloud.gateway.config.HttpClientCustomizer;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;

/**
 * Reactor Netty's own DNS resolver caches answers for their TTL; Docker's DNS hands out 600 s, so
 * after a backend container is recreated (new IP) the gateway kept dialing the old address for up to
 * ten minutes. Use the JDK resolver with a short cache instead, so a redeploy is picked up in seconds.
 */
@Configuration
public class DnsConfig {
    static {
        Security.setProperty("networkaddress.cache.ttl", "5");
        Security.setProperty("networkaddress.cache.negative.ttl", "1");
    }

    @Bean
    HttpClientCustomizer jdkDnsResolver() {
        return client -> client.resolver(DefaultAddressResolverGroup.INSTANCE);
    }
}
