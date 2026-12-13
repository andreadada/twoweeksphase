package link.sharedworld.integration;
import org.junit.jupiter.api.Test;
import static org.junit.jupiter.api.Assertions.*;

class JoinTargetValidationTest {
    @Test void acceptsHostAndVpnEndpoints() {
        for (String target : new String[]{"skater-treason.de.e4mc.link", "host.example.org:25566",
                "100.64.0.12:25565", "[2001:db8::1]:25565", "2001:db8::1", "localhost"}) {
            assertTrue(JoinTargetValidation.isValid(target), target);
        }
        assertEquals("host.example.org", JoinTargetValidation.requireValid(" host.example.org "));
    }

    @Test void rejectsMalformedAddresses() {
        for (String target : new String[]{"", " ", ":25565", "host:", "host:0", "host:65536",
                "https://host.example.org", "host/path", "host name", "user@host", "[bad]:25565"}) {
            assertFalse(JoinTargetValidation.isValid(target), target);
        }
    }

    @Test void onlyRecognizesE4mcChatDomains() {
        assertTrue(JoinTargetValidation.isE4mcDomain("new-host.eu.e4mc.link"));
        assertFalse(JoinTargetValidation.isE4mcDomain("e4mc.link.example.com"));
        assertFalse(JoinTargetValidation.isE4mcDomain("IMPD-4PY6-RQZQ"));
    }

    @Test void requireValidRejectsMalformedEndpointBeforeAnyConnectionCanStart() {
        for (String invalid : new String[]{null, "", " ", ":25565", "https://example.org", "host:99999"}) {
            assertThrows(IllegalArgumentException.class, () -> JoinTargetValidation.requireValid(invalid));
        }
    }
}
