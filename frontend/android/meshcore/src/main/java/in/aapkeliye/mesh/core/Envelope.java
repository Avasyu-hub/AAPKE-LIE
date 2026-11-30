package in.aapkeliye.mesh.core;

import java.nio.charset.StandardCharsets;
import java.time.Instant;
import java.util.Map;

/**
 * Outside of one sealed claim package (v2). Relay phones can read these details and check the
 * sealing phone's signature, but cannot open the claim itself (only the server can).
 */
public final class Envelope {
    public final String claimId;
    public final String priority;      // "urgent" | "normal"
    public final long createdAtMs;
    public final long expiresAtMs;
    public final String deviceKey;     // SPKI (base64) of the phone that sealed it
    public final String deviceKeyId;   // short fingerprint of deviceKey, for rate limits
    public final int size;             // bytes of the whole package JSON
    public final String sha256;        // of the whole package JSON (identifies this exact copy)

    private Envelope(String claimId, String priority, long createdAtMs, long expiresAtMs, String deviceKey,
                     int size, String sha256) {
        this.claimId = claimId;
        this.priority = priority;
        this.createdAtMs = createdAtMs;
        this.expiresAtMs = expiresAtMs;
        this.deviceKey = deviceKey;
        this.deviceKeyId = Crypto.sha256Hex(Crypto.utf8(deviceKey)).substring(0, 16);
        this.size = size;
        this.sha256 = sha256;
    }

    public boolean urgent() { return "urgent".equals(priority); }

    /** Read and check a package. Throws IllegalArgumentException if it is not a valid, intact v2 package. */
    public static Envelope parseAndVerify(byte[] json, long maxBytes) {
        if (json.length > maxBytes) throw new IllegalArgumentException("package too large");
        Map<String, Object> m = MiniJson.parseObject(new String(json, StandardCharsets.UTF_8));
        Object v = m.get("v");
        if (!(v instanceof Double) || ((Double) v).intValue() != 2) throw new IllegalArgumentException("not a v2 package");
        String id = req(m, "claim_id"), created = req(m, "created_at"), prio = req(m, "priority");
        String expires = req(m, "expires_at"), dkey = req(m, "device_key"), ct = req(m, "ct"), sig = req(m, "sig");
        req(m, "key");
        req(m, "iv");
        if (!"urgent".equals(prio) && !"normal".equals(prio)) throw new IllegalArgumentException("bad priority");
        if (id.length() > 80) throw new IllegalArgumentException("bad claim id");
        String head = "2|" + id + "|" + created + "|" + prio + "|" + expires + "|" + dkey;
        String signed = head + "|" + Crypto.sha256Hex(Crypto.b64(ct));
        if (!Crypto.verifyP256(dkey, Crypto.utf8(signed), Crypto.b64(sig))) {
            throw new IllegalArgumentException("signature does not match (altered or damaged)");
        }
        return new Envelope(id, prio, Instant.parse(created).toEpochMilli(), Instant.parse(expires).toEpochMilli(),
                dkey, json.length, Crypto.sha256Hex(json));
    }

    private static String req(Map<String, Object> m, String k) {
        Object v = m.get(k);
        if (!(v instanceof String) || ((String) v).isEmpty()) throw new IllegalArgumentException("missing " + k);
        return (String) v;
    }
}
