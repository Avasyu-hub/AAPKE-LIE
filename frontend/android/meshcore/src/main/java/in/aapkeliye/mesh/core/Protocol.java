package in.aapkeliye.mesh.core;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.DataInputStream;
import java.io.DataOutputStream;
import java.io.IOException;
import java.util.ArrayList;
import java.util.List;

/**
 * The small messages two phones exchange when they meet (whole packages travel separately):
 *   HELLO   - "these are the packages I carry, and the receipts I know"
 *   WANT    - "please send me these packages"
 *   RECEIPT - "these claims reached the office" (signed by the server; delete your copies)
 */
public final class Protocol {
    private Protocol() {}

    static final byte M1 = 'A', M2 = 'L', VERSION = 1;
    public static final byte HELLO = 1, WANT = 2, RECEIPT = 3;
    static final int MAX_LIST = 500;

    public static final class Summary {
        public final String claimId;
        public final int size;
        public final boolean urgent;
        public final long expiresAtMs;

        public Summary(String claimId, int size, boolean urgent, long expiresAtMs) {
            this.claimId = claimId;
            this.size = size;
            this.urgent = urgent;
            this.expiresAtMs = expiresAtMs;
        }
    }

    public static final class Message {
        public byte type;
        public String nodeId = "";
        public final List<Summary> carrying = new ArrayList<Summary>();
        public final List<String> receiptIds = new ArrayList<String>();
        public final List<String> wanted = new ArrayList<String>();
        public final List<byte[]> receipts = new ArrayList<byte[]>();
    }

    public static byte[] hello(String nodeId, List<Summary> carrying, List<String> receiptIds) {
        return write(HELLO, out -> {
            out.writeUTF(nodeId);
            out.writeInt(Math.min(carrying.size(), MAX_LIST));
            for (int i = 0; i < Math.min(carrying.size(), MAX_LIST); i++) {
                Summary s = carrying.get(i);
                out.writeUTF(s.claimId);
                out.writeInt(s.size);
                out.writeBoolean(s.urgent);
                out.writeLong(s.expiresAtMs);
            }
            writeList(out, receiptIds);
        });
    }

    public static byte[] want(List<String> ids) { return write(WANT, out -> writeList(out, ids)); }

    public static byte[] receipts(List<byte[]> receiptJson) {
        return write(RECEIPT, out -> {
            out.writeInt(Math.min(receiptJson.size(), MAX_LIST));
            for (int i = 0; i < Math.min(receiptJson.size(), MAX_LIST); i++) {
                byte[] r = receiptJson.get(i);
                out.writeInt(r.length);
                out.write(r);
            }
        });
    }

    public static Message read(byte[] data) {
        try {
            DataInputStream in = new DataInputStream(new ByteArrayInputStream(data));
            if (in.readByte() != M1 || in.readByte() != M2) throw new IllegalArgumentException("not a mesh message");
            if (in.readByte() != VERSION) throw new IllegalArgumentException("unsupported mesh message version");
            Message m = new Message();
            m.type = in.readByte();
            if (m.type == HELLO) {
                m.nodeId = in.readUTF();
                int n = bounded(in.readInt());
                for (int i = 0; i < n; i++) {
                    m.carrying.add(new Summary(in.readUTF(), in.readInt(), in.readBoolean(), in.readLong()));
                }
                readList(in, m.receiptIds);
            } else if (m.type == WANT) {
                readList(in, m.wanted);
            } else if (m.type == RECEIPT) {
                int n = bounded(in.readInt());
                for (int i = 0; i < n; i++) {
                    int len = in.readInt();
                    if (len < 0 || len > 8192) throw new IllegalArgumentException("receipt too large");
                    byte[] r = new byte[len];
                    in.readFully(r);
                    m.receipts.add(r);
                }
            } else {
                throw new IllegalArgumentException("unknown mesh message type " + m.type);
            }
            return m;
        } catch (IOException e) {
            throw new IllegalArgumentException("truncated mesh message", e);
        }
    }

    private interface Body { void write(DataOutputStream out) throws IOException; }

    private static byte[] write(byte type, Body body) {
        try {
            ByteArrayOutputStream b = new ByteArrayOutputStream();
            DataOutputStream out = new DataOutputStream(b);
            out.writeByte(M1);
            out.writeByte(M2);
            out.writeByte(VERSION);
            out.writeByte(type);
            body.write(out);
            out.flush();
            return b.toByteArray();
        } catch (IOException e) {
            throw new IllegalStateException(e);
        }
    }

    private static void writeList(DataOutputStream out, List<String> ids) throws IOException {
        int n = Math.min(ids.size(), MAX_LIST);
        out.writeInt(n);
        for (int i = 0; i < n; i++) out.writeUTF(ids.get(i));
    }

    private static void readList(DataInputStream in, List<String> into) throws IOException {
        int n = bounded(in.readInt());
        for (int i = 0; i < n; i++) into.add(in.readUTF());
    }

    private static int bounded(int n) {
        if (n < 0 || n > MAX_LIST) throw new IllegalArgumentException("list too long");
        return n;
    }
}
