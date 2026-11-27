package io.github.mamesj.pokemonds;

import android.content.Context;
import android.system.ErrnoException;
import android.system.Os;
import android.system.OsConstants;
import android.util.Log;
import java.io.BufferedReader;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.FileReader;
import java.io.IOException;
import java.io.RandomAccessFile;
import java.nio.charset.StandardCharsets;
import java.util.HashMap;
import java.util.Locale;
import java.util.Map;

public final class DirectRomLinks {
    private static final String TAG = "FullDexDirect3DS";
    private static final String TEST_PACKAGE = "io.github.mamesj.pokemonds.launchertest";
    private static final byte[] MARKER = "FULLDEX ROTATE TEST DIRECT ROM v1\n".getBytes(StandardCharsets.US_ASCII);
    private static final String[] IDS = { "0004000000055D00", "0004000000055E00",
        "000400000011C400", "000400000011C500", "00040000001B5000", "00040000001B5100" };
    private static final Map<String, File> direct = new HashMap<>();

    private DirectRomLinks() {}

    public static synchronized File gameFolder(String id, File fallback) {
        File folder = direct.get(id);
        return folder != null ? folder : fallback;
    }

    public static synchronized void prepare(Context context) {
        if (!TEST_PACKAGE.equals(context.getPackageName())) return;
        File app = context.getExternalFilesDir(null);
        if (app == null) return;
        direct.clear();
        for (String id : IDS) {
            File marker = new File(new File(app, "3ds/" + id), "game.3ds");
            try { if (isMarker(marker) && !marker.delete()) throw new IOException("Could not clear stale marker"); }
            catch (IOException e) { Log.e(TAG, id + ": " + e.getMessage()); }
        }
        File config = new File(app, "direct-3ds.tsv");
        if (!config.isFile()) return;
        try (BufferedReader in = new BufferedReader(new FileReader(config))) {
            for (int i = 0; i < IDS.length; ++i) {
                String row = in.readLine();
                if (row == null) break;
                try { add(context.getFilesDir(), app, row); }
                catch (Exception error) { Log.e(TAG, "Direct ROM setup: " + error.getMessage()); }
            }
        } catch (IOException error) {
            Log.e(TAG, "Direct ROM manifest: " + error.getMessage());
        }
    }

    private static void add(File internal, File app, String row) throws IOException, ErrnoException {
        String[] parts = row.split("\t", -1);
        if (parts.length != 2) throw new IOException("Malformed ROM row");
        String id = parts[0];
        boolean supported = false;
        for (String known : IDS) if (known.equals(id)) supported = true;
        if (!supported || direct.containsKey(id)) throw new IOException("Unsupported or duplicate 3DS title ID");
        File rom = new File(parts[1]).getCanonicalFile();
        String path = rom.getPath();
        if (!parts[1].equals(path) || !path.matches("/storage/[A-Fa-f0-9]{4}-[A-Fa-f0-9]{4}/[^\r\n]+\\.3ds")
                || !rom.isFile() || !rom.canRead() || !id.equals(identify(rom))) {
            throw new IOException("ROM is unavailable or does not match the title ID: " + id);
        }
        File external = new File(app, "3ds/" + id).getCanonicalFile();
        if (!external.getPath().startsWith(app.getCanonicalPath() + "/3ds/")) throw new IOException("Unexpected external game path");
        if (!external.isDirectory() && !external.mkdirs()) throw new IOException("Could not create external game data directory");
        File marker = new File(external, "game.3ds");
        if (marker.exists()) throw new IOException("Existing game image kept for " + id);
        File dir = new File(internal, "direct-3ds/" + id);
        if (!dir.isDirectory() && !dir.mkdirs()) throw new IOException("Could not create private game folder");
        if (!dir.getCanonicalPath().startsWith(internal.getCanonicalPath() + "/direct-3ds/")) throw new IOException("Unexpected private game path");
        File data = new File(external, "data");
        if (!data.isDirectory() && !data.mkdirs()) throw new IOException("Could not create game save data directory");
        ensureLink(new File(dir, "data"), data.getPath());
        File link = new File(dir, "game.3ds");
        ensureLink(link, path);
        if (!link.canRead() || !id.equals(identify(link))) throw new IOException("Cannot read SD ROM through private reference");
        File temp = File.createTempFile(".direct-rom-", ".part", external);
        try {
            try (FileOutputStream out = new FileOutputStream(temp)) { out.write(MARKER); }
            if (marker.exists() || !temp.renameTo(marker)) throw new IOException("Could not publish direct ROM entry");
        } finally { temp.delete(); }
        direct.put(id, dir);
        Log.i(TAG, id + " read from SD through the private game path; no ROM copied");
    }

    private static void ensureLink(File link, String path) throws ErrnoException, IOException {
        try {
            if (OsConstants.S_ISLNK(Os.lstat(link.getPath()).st_mode) && path.equals(Os.readlink(link.getPath()))) return;
            throw new IOException("Existing path kept: " + link.getName());
        } catch (ErrnoException missing) {
            if (missing.errno != OsConstants.ENOENT) throw missing;
        }
        Os.symlink(path, link.getPath());
    }

    private static boolean isMarker(File file) throws IOException {
        if (!file.isFile() || file.length() != MARKER.length) return false;
        try (FileInputStream in = new FileInputStream(file)) {
            for (byte value : MARKER) if (in.read() != (value & 255)) return false;
            return in.read() == -1;
        }
    }

    private static String identify(File file) throws IOException {
        try (RandomAccessFile in = new RandomAccessFile(file, "r")) {
            in.seek(0x100);
            if (in.readInt() != 0x4e435344) throw new IOException("Not an NCSD cartridge image");
            in.skipBytes(4);
            return String.format(Locale.ROOT, "%016X", Long.reverseBytes(in.readLong()));
        }
    }
}
