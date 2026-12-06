package com.tagundo.elichika.mv;

import android.content.Context;
import android.os.Process;
import android.os.SystemClock;
import android.util.Log;

import org.json.JSONObject;

import java.io.DataInputStream;
import java.io.File;
import java.io.IOException;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.Proxy;
import java.net.URI;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.nio.file.FileAlreadyExistsException;
import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.Path;
import java.nio.file.attribute.PosixFilePermissions;
import java.util.Arrays;
import java.util.UUID;

/** Owns the stock player's loopback server for one Unity worker process. */
final class NativeMvPreviewServer {
    private static final String TAG = "ElichikaNativeMV";
    private static final long START_TIMEOUT_MS = 300_000;

    private final Context context;
    private final String stockCatalogToken;
    private final String previewLineup;
    private volatile java.lang.Process child;
    private volatile boolean closed;
    private byte[] pendingProfile;

    NativeMvPreviewServer(Context context, String stockCatalogToken, int live, int deckType, String lineup) {
        this.context = context;
        this.stockCatalogToken = stockCatalogToken;
        // The bridge and private worker have already validated and serialized the members.
        previewLineup = lineup == null ? null :
                "{\"liveId\":" + live + ",\"deckType\":" + deckType + ",\"members\":" + lineup + "}";
    }

    void start(Runnable ready, Runnable failed) {
        new Thread(() -> {
            try {
                launch(ready);
            } catch (IOException | InterruptedException | RuntimeException failure) {
                if (failure instanceof InterruptedException) Thread.currentThread().interrupt();
            } finally {
                stopChild();
                if (!closed) failed.run();
            }
        }, "Original MV preview server").start();
    }

    private void launch(Runnable ready) throws IOException, InterruptedException {
        final Path source = context.getFilesDir().toPath().toRealPath();
        final Path root = source.resolve("native-mv-preview");
        final var directoryMode = PosixFilePermissions.fromString("rwx------");
        try {
            Files.createDirectory(root, PosixFilePermissions.asFileAttribute(directoryMode));
        } catch (FileAlreadyExistsException existing) {
            if (!Files.isDirectory(root, LinkOption.NOFOLLOW_LINKS) ||
                    !directoryMode.equals(Files.getPosixFilePermissions(root, LinkOption.NOFOLLOW_LINKS))) {
                throw new IOException("Invalid private preview directory");
            }
        }
        final Path handoff = root.resolve("native-mv-handoff.bin");
        final String token = UUID.randomUUID().toString().replace("-", "");
        final File binary = new File(context.getApplicationInfo().nativeLibraryDir, "libelichika.so");
        final ProcessBuilder launch = new ProcessBuilder(binary.getAbsolutePath(), "native-mv-preview")
                .directory(root.toFile()).redirectErrorStream(true).redirectOutput(new File("/dev/null"));
        launch.environment().put("ELICHIKA_MV_PREVIEW_ROOT", root.toString());
        launch.environment().put("ELICHIKA_MV_PREVIEW_SOURCE", source.toString());
        launch.environment().put("ELICHIKA_MV_PREVIEW_PARENT_PID", Integer.toString(Process.myPid()));
        if (stockCatalogToken == null) launch.environment().remove("ELICHIKA_MV_PREVIEW_STOCK_TOKEN");
        else launch.environment().put("ELICHIKA_MV_PREVIEW_STOCK_TOKEN", stockCatalogToken);
        if (previewLineup == null) launch.environment().remove("ELICHIKA_MV_PREVIEW_LINEUP");
        else launch.environment().put("ELICHIKA_MV_PREVIEW_LINEUP", previewLineup);
        launch.environment().put("ELICHIKA_READY_TOKEN", token);
        launch.environment().put("HOME", root.toString());

        if (closed) return;
        final java.lang.Process process = launch.start();
        child = process;
        process.getOutputStream().close();
        final long until = SystemClock.elapsedRealtime() + START_TIMEOUT_MS;
        while (!closed && process.isAlive() && SystemClock.elapsedRealtime() < until) {
            final byte[] profile = readProfile(handoff);
            if (profile != null) {
                boolean delivered = false;
                try {
                    final ByteBuffer header = ByteBuffer.wrap(profile);
                    final long magic = header.getLong();
                    final int port = header.getInt();
                    if (magic == NativeMvActivity.PREVIEW_PROFILE_MAGIC && port >= 1024 && port <= 65535 &&
                            responds(port, token) && !closed && process.isAlive()) {
                        Files.delete(handoff);
                        delivered = publishProfile(profile);
                    }
                } finally {
                    if (!delivered) Arrays.fill(profile, (byte) 0);
                }
                if (delivered) {
                    ready.run();
                    process.waitFor();
                    return;
                }
            }
            Thread.sleep(250);
        }
    }

    private synchronized boolean publishProfile(byte[] profile) {
        if (closed) return false;
        if (stockCatalogToken != null) Log.i(TAG, "MV_EDITOR private preview stock catalog ready");
        Log.i(TAG, "MV_EDITOR private preview server handoff ready");
        pendingProfile = profile;
        return true;
    }

    synchronized byte[] takeProfile() {
        final byte[] profile = pendingProfile;
        pendingProfile = null;
        return profile;
    }

    private static byte[] readProfile(Path path) throws IOException {
        if (!Files.isRegularFile(path, LinkOption.NOFOLLOW_LINKS)) return null;
        final byte[] profile = new byte[NativeMvActivity.PREVIEW_PROFILE_SIZE];
        try {
            if (!PosixFilePermissions.fromString("rw-------").equals(
                    Files.getPosixFilePermissions(path, LinkOption.NOFOLLOW_LINKS))) {
                throw new IOException("Invalid private preview handoff mode");
            }
            try (DataInputStream input = new DataInputStream(Files.newInputStream(path, LinkOption.NOFOLLOW_LINKS))) {
                input.readFully(profile);
                if (input.read() != -1) throw new IOException("Invalid private preview handoff size");
            }
            return profile;
        } catch (IOException failure) {
            Arrays.fill(profile, (byte) 0);
            // An exiting child can replace or remove a handoff before it is read.
            if (!Files.exists(path, LinkOption.NOFOLLOW_LINKS)) return null;
            throw failure;
        }
    }

    private static boolean responds(int port, String token) {
        HttpURLConnection connection = null;
        try {
            connection = (HttpURLConnection) URI.create("http://127.0.0.1:" + port + "/_elichika/ready")
                    .toURL().openConnection(Proxy.NO_PROXY);
            connection.setInstanceFollowRedirects(false);
            connection.setConnectTimeout(500);
            connection.setReadTimeout(500);
            if (connection.getResponseCode() != 200) return false;
            final byte[] body = new byte[256];
            final long until = SystemClock.elapsedRealtime() + 1_000;
            try (InputStream input = connection.getInputStream()) {
                int length = 0;
                while (length < body.length && SystemClock.elapsedRealtime() < until) {
                    final int count = input.read(body, length, body.length - length);
                    if (count < 0) {
                        final JSONObject proof = new JSONObject(new String(body, 0, length, StandardCharsets.UTF_8));
                        return Boolean.TRUE.equals(proof.opt("ready")) && token.equals(proof.opt("token"));
                    }
                    length += count;
                }
            }
            return false;
        } catch (Exception unavailable) {
            return false;
        } finally {
            if (connection != null) connection.disconnect();
        }
    }

    boolean isAlive() {
        final java.lang.Process current = child;
        return !closed && current != null && current.isAlive();
    }

    synchronized void close() {
        closed = true;
        if (pendingProfile != null) {
            Arrays.fill(pendingProfile, (byte) 0);
            pendingProfile = null;
        }
        stopChild();
    }

    private void stopChild() {
        final java.lang.Process process = child;
        if (process != null && process.isAlive()) process.destroy();
    }
}
