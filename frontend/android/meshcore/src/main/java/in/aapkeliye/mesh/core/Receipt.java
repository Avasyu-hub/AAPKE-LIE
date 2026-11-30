package in.aapkeliye.mesh.core;

import java.nio.charset.StandardCharsets;
import java.util.Map;

/** "Your claim reached the relief office" - signed by the server, carried back through the mesh. */
public final class Receipt {
    public final String claimId;
    public final String createdAt;
    public final String message;
    public final byte[] json;   // the server's receipt exactly as received

    private Receipt(String claimId, String createdAt, String message, byte[] json) {
        this.claimId = claimId;
        this.createdAt = createdAt;
        this.message = message;
        this.json = json;
    }

    /** Parse and verify against the server's P-256 receipt key (from /mesh/public-key). */
    public static Receipt parseAndVerify(byte[] json, String serverReceiptKeyP256) {
        Map<String, Object> m = MiniJson.parseObject(new String(json, StandardCharsets.UTF_8));
        String id = MiniJson.str(m, "claim_id"), at = MiniJson.str(m, "created_at"), msg = MiniJson.str(m, "message");
        String sig = MiniJson.str(m, "signature_p256");
        if (id == null || at == null || msg == null || sig == null) throw new IllegalArgumentException("incomplete receipt");
        if (serverReceiptKeyP256 == null || serverReceiptKeyP256.isEmpty()) {
            throw new IllegalArgumentException("no server receipt key: cannot verify");
        }
        byte[] canonical = Crypto.utf8(id + "|" + at + "|" + msg);
        if (!Crypto.verifyP256(serverReceiptKeyP256, canonical, Crypto.b64(sig))) {
            throw new IllegalArgumentException("receipt signature does not match");
        }
        return new Receipt(id, at, msg, json);
    }
}
