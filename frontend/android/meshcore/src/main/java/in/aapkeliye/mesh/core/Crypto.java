package in.aapkeliye.mesh.core;

import java.io.ByteArrayOutputStream;
import java.math.BigInteger;
import java.nio.charset.StandardCharsets;
import java.security.KeyFactory;
import java.security.MessageDigest;
import java.security.PublicKey;
import java.security.Signature;
import java.security.spec.X509EncodedKeySpec;
import java.util.Base64;

/** ECDSA P-256 checks and SHA-256, using only java.security (works on every Android version we support). */
public final class Crypto {
    private Crypto() {}

    public static byte[] sha256(byte[] data) {
        try {
            return MessageDigest.getInstance("SHA-256").digest(data);
        } catch (Exception e) {
            throw new IllegalStateException(e);
        }
    }

    public static String hex(byte[] b) {
        StringBuilder s = new StringBuilder(b.length * 2);
        for (byte x : b) s.append(Character.forDigit((x >> 4) & 0xF, 16)).append(Character.forDigit(x & 0xF, 16));
        return s.toString();
    }

    public static String sha256Hex(byte[] data) { return hex(sha256(data)); }

    public static byte[] b64(String text) { return Base64.getDecoder().decode(text); }

    public static PublicKey p256(String spkiB64) throws Exception {
        return KeyFactory.getInstance("EC").generatePublic(new X509EncodedKeySpec(b64(spkiB64)));
    }

    /** WebCrypto / P1363 signature (r||s) -> DER, which java.security expects. */
    public static byte[] rawToDer(byte[] raw) {
        if (raw.length != 64) throw new IllegalArgumentException("signature must be 64 bytes");
        byte[] r = derInt(slice(raw, 0)), s = derInt(slice(raw, 32));
        ByteArrayOutputStream o = new ByteArrayOutputStream();
        o.write(0x30);
        o.write(r.length + s.length);
        o.write(r, 0, r.length);
        o.write(s, 0, s.length);
        return o.toByteArray();
    }

    private static byte[] slice(byte[] a, int off) {
        byte[] b = new byte[32];
        System.arraycopy(a, off, b, 0, 32);
        return b;
    }

    private static byte[] derInt(byte[] v) {
        byte[] t = new BigInteger(1, v).toByteArray(); // minimal, with a leading 0 when the top bit is set
        byte[] out = new byte[t.length + 2];
        out[0] = 0x02;
        out[1] = (byte) t.length;
        System.arraycopy(t, 0, out, 2, t.length);
        return out;
    }

    public static boolean verifyP256(String spkiB64, byte[] message, byte[] rawSig) {
        try {
            Signature v = Signature.getInstance("SHA256withECDSA");
            v.initVerify(p256(spkiB64));
            v.update(message);
            return v.verify(rawToDer(rawSig));
        } catch (Exception e) {
            return false;
        }
    }

    public static byte[] utf8(String s) { return s.getBytes(StandardCharsets.UTF_8); }
}
