package in.aapkeliye.mesh.core;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.RandomAccessFile;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Collection;
import java.util.LinkedHashMap;
import java.util.Map;

/**
 * Keeps carried packages and receipts as files (Android: inside the app's private storage, so
 * other apps cannot read them). Survives the phone restarting. File names are fingerprints of
 * the claim ID, so a hostile ID can never point outside the folder.
 */
public final class FileStore implements MeshStore {
    private final File pkgDir, rcptDir;
    private final MemoryStore cache = new MemoryStore();
    private final String receiptKey;

    public FileStore(File root, String serverReceiptKeyP256, long maxPackageBytes) {
        this.pkgDir = new File(root, "packages");
        this.rcptDir = new File(root, "receipts");
        this.receiptKey = serverReceiptKeyP256;
        if (!pkgDir.isDirectory() && !pkgDir.mkdirs()) throw new IllegalStateException("cannot create " + pkgDir);
        if (!rcptDir.isDirectory() && !rcptDir.mkdirs()) throw new IllegalStateException("cannot create " + rcptDir);
        load(maxPackageBytes);
    }

    private static String fileName(String claimId) {
        return Crypto.sha256Hex(Crypto.utf8(claimId)).substring(0, 40);
    }

    private void load(long maxPackageBytes) {
        File[] files = pkgDir.listFiles();
        if (files != null) for (File f : files) {
            if (!f.getName().endsWith(".json")) continue;
            try {
                byte[] data = readAll(f);
                Envelope e = Envelope.parseAndVerify(data, maxPackageBytes);
                Map<String, String> meta = readMeta(new File(pkgDir, f.getName().replace(".json", ".meta")));
                boolean own = "1".equals(meta.get("own"));
                long at = parseLong(meta.get("received_at"), f.lastModified());
                cache.put(new Item(e, own, at), data);
            } catch (Exception ex) {
                //noinspection ResultOfMethodCallIgnored
                f.delete();  // damaged file: drop it
            }
        }
        File[] rs = rcptDir.listFiles();
        if (rs != null) for (File f : rs) {
            if (!f.getName().endsWith(".json")) continue;
            try {
                Receipt r = Receipt.parseAndVerify(readAll(f), receiptKey);
                cache.putReceipt(new StoredReceipt(r, f.lastModified()));
            } catch (Exception ex) {
                //noinspection ResultOfMethodCallIgnored
                f.delete();
            }
        }
    }

    public synchronized Collection<Item> items() { return cache.items(); }
    public synchronized Item get(String id) { return cache.get(id); }
    public synchronized byte[] read(String id) { return cache.read(id); }

    public synchronized void put(Item item, byte[] json) {
        String n = fileName(item.envelope.claimId);
        try {
            writeAtomic(new File(pkgDir, n + ".json"), json);
            writeAtomic(new File(pkgDir, n + ".meta"),
                    ("own=" + (item.own ? "1" : "0") + "\nreceived_at=" + item.receivedAtMs + "\n").getBytes(StandardCharsets.UTF_8));
            cache.put(item, json);
        } catch (IOException e) {
            throw new IllegalStateException("phone storage full or unavailable", e);
        }
    }

    public synchronized void remove(String id) {
        String n = fileName(id);
        //noinspection ResultOfMethodCallIgnored
        new File(pkgDir, n + ".json").delete();
        //noinspection ResultOfMethodCallIgnored
        new File(pkgDir, n + ".meta").delete();
        cache.remove(id);
    }

    public synchronized Collection<StoredReceipt> receipts() { return cache.receipts(); }
    public synchronized StoredReceipt receipt(String id) { return cache.receipt(id); }

    public synchronized void putReceipt(StoredReceipt r) {
        try {
            writeAtomic(new File(rcptDir, fileName(r.receipt.claimId) + ".json"), r.receipt.json);
            cache.putReceipt(r);
        } catch (IOException e) {
            throw new IllegalStateException(e);
        }
    }

    public synchronized void removeReceipt(String id) {
        //noinspection ResultOfMethodCallIgnored
        new File(rcptDir, fileName(id) + ".json").delete();
        cache.removeReceipt(id);
    }

    // ------------------------------------------------------------------ file helpers

    private static void writeAtomic(File f, byte[] data) throws IOException {
        File tmp = new File(f.getPath() + ".tmp");
        FileOutputStream out = new FileOutputStream(tmp);
        try {
            out.write(data);
            out.getFD().sync();
        } finally {
            out.close();
        }
        if (!tmp.renameTo(f)) {
            //noinspection ResultOfMethodCallIgnored
            f.delete();
            if (!tmp.renameTo(f)) throw new IOException("cannot save " + f);
        }
    }

    private static byte[] readAll(File f) throws IOException {
        RandomAccessFile r = new RandomAccessFile(f, "r");
        try {
            byte[] b = new byte[(int) r.length()];
            r.readFully(b);
            return b;
        } finally {
            r.close();
        }
    }

    private static Map<String, String> readMeta(File f) {
        Map<String, String> m = new LinkedHashMap<String, String>();
        try {
            for (String line : new String(readAll(f), StandardCharsets.UTF_8).split("\n")) {
                int eq = line.indexOf('=');
                if (eq > 0) m.put(line.substring(0, eq), line.substring(eq + 1).trim());
            }
        } catch (IOException ignored) {
            // missing meta: treat as relayed
        }
        return m;
    }

    private static long parseLong(String v, long def) {
        try {
            return v == null ? def : Long.parseLong(v);
        } catch (NumberFormatException e) {
            return def;
        }
    }

    /** For the status screen. */
    public synchronized ArrayList<String> claimIds() {
        ArrayList<String> ids = new ArrayList<String>();
        for (Item it : cache.items()) ids.add(it.envelope.claimId);
        return ids;
    }
}
