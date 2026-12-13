package link.sharedworld.integration;

import com.google.common.net.HostAndPort;
import com.google.common.net.InetAddresses;
import java.net.IDN;
import java.util.Locale;

/** Validate before handing an address to vanilla, whose parser can silently
 * substitute the empty host and default port on malformed input. No DNS I/O. */
public final class JoinTargetValidation {
    private JoinTargetValidation() {}

    public static String requireValid(String target) {
        if (!isValid(target)) {
            throw new IllegalArgumentException("SharedWorld received an invalid host address. Return to SharedWorld and join again.");
        }
        return target.trim();
    }

    public static boolean isValid(String target) {
        if (target == null) return false;
        String address = target.trim();
        if (address.isEmpty() || address.length() > 260 || address.chars().anyMatch(c -> Character.isWhitespace(c) || Character.isISOControl(c))) return false;
        try {
            if (address.endsWith(":") && !InetAddresses.isInetAddress(address)) return false;
            HostAndPort parsed = HostAndPort.fromString(address).withDefaultPort(25565);
            String host = parsed.getHost();
            if (host.isEmpty() || parsed.getPort() < 1 || parsed.getPort() > 65535) return false;
            if (InetAddresses.isInetAddress(host)) return true;
            String ascii = IDN.toASCII(host, IDN.USE_STD3_ASCII_RULES);
            return !ascii.isBlank() && ascii.length() <= 253 && !ascii.equals(".");
        } catch (IllegalArgumentException ex) {
            return false;
        }
    }

    static boolean isE4mcDomain(String value) {
        if (!isValid(value)) return false;
        String host = HostAndPort.fromString(value.trim()).getHost().toLowerCase(Locale.ROOT);
        return host.endsWith(".e4mc.link") && host.length() > ".e4mc.link".length();
    }
}
