package com.tagundo.elichika.mv;

import java.io.File;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Enumeration;
import java.util.HashSet;
import java.util.List;
import java.util.Set;
import java.util.zip.ZipEntry;
import java.util.zip.ZipFile;

/** Private QA input for the one original GL MV fixture. Unity still owns the cache ledger. */
final class StockMvFixtureCache {
    private static final long MAX_ZIP_BYTES = 68_762_371 + 1024 * 1024;
    private static final LinkOption NO_LINKS = LinkOption.NOFOLLOW_LINKS;
    private static final List<Pack> PACKS = Arrays.asList(
            new Pack("pkg2/20xv34", 468999, "5974785c6864e1f2249918af6fa934677a555f717ba4a03a42c4e2438b96bd74"),
            new Pack("pkg2/2l3f4e", 9192924, "7afc97d25196e34819d485aeb4d57fef96e68aa4ebbff9828891e7d1d0a1dcad"),
            new Pack("pkg3/3j6x7y", 792922, "98e43a161e49dc3326da6017b792ccd639dc625e18de6beca2315fc5c999714e"),
            new Pack("pkg4/44dev4", 9440, "4c7ec131d6c56120f2f39ac2e7df6149b56a5fb9ac2060b8fdb23a8547f76af7"),
            new Pack("pkg5/5dr8om", 1104736, "930028b833214f4f02c50d7e37aba4912dcdd02b065cc60c62f0b3839c8684d3"),
            new Pack("pkg7/72syqz", 45705, "d957182245cd1eacd630db1dfc2e2300ce77b17edeb6c73e4612a7e5087571fd"),
            new Pack("pkg7/7h1qb3", 2459921, "7c8db92076a7636abf44bdb616e379372af68f3a60e1f27c1269862e451b9ba1"),
            new Pack("pkgd/d09zd7", 2057741, "d2ee458b27b33fb7233ec4ec1edd4ecb139e8ee2183b89258a7888b15b60585e"),
            new Pack("pkgd/delkx5", 1401125, "1bea6c502d53805978da9a8823a2b38dab55e8d3a2748c38d96e087eb13a26b4"),
            new Pack("pkge/ebw8c8", 95472, "3d28b8e9c20df16fddefd239d344c7f4f7cf3bfdebaf1bb95058caac93d1aa8d"),
            new Pack("pkge/erjj4r", 2352256, "92b500f64b28bdfb05a819637f90b361637383ac69af437e8e96b8bc4625baa6"),
            new Pack("pkgg/gq8ip4", 1394824, "91e508ae7632cffea2af1b8fdf1887f4e99b6ab673a9086d2508365e517fa35e"),
            new Pack("pkgh/huxh2i", 3525209, "5e133c45599acee2579d37285155481edc7853a9df18be8cf62cdc3c49ad5039"),
            new Pack("pkgh/hwqiex", 170546, "20c00bdbce403b86b163d20bc306de0b0811659d5c1104f9f7b94c5a76cfdeaa"),
            new Pack("pkgi/if153x", 3735727, "a2b7b5818aba1b2ac40bd61ede32d7fc4f4b5e42f67bc04264b6433f36a15c95"),
            new Pack("pkgj/j5bpp2", 1109487, "8e65d337da520c076fe67aef3153875a72a156ce7260b8c693f6a4a260e0d27f"),
            new Pack("pkgk/kgd5wh", 1505596, "e40ce72630489a903212e4ec0c2d2951ef05438c83886e315395942c711c360c"),
            new Pack("pkgl/lhidk6", 770988, "78563a3d9f2771a6dc02f3cf8e551e327b76b245ddb41fce3a8daad45b7c73f6"),
            new Pack("pkgn/nxdmon", 9151, "0884c112761bda0608cb68821db6f4e5a75bcf2e4664006be4b089d406c2667a"),
            new Pack("pkgp/pxzhsm", 91210, "a993a6930e1a6df2e38af0f88892985c969966cf368c52c4c43cc6a48d5b452c"),
            new Pack("pkgr/r3rk7n", 10450355, "51698c12dc362705e8cdf6ac8ef0a7e8b6638bc0a460fe76629968552618ff0d"),
            new Pack("pkgs/s2wvq8", 4258358, "db5bcc73ba5b29e80db5e7fe6957e25fd360137f70c74c5ea04fa8d3c5e83818"),
            new Pack("pkgt/t9h11f", 10426730, "06f829e37782cdab12d41e699dec5def8eeff3432a479454f1d3ca17ce620e4c"),
            new Pack("pkgw/wr985y", 9010365, "32f795f2d986eafa99afdac607e45a7927fe624130ea5f3f9e1ff24238ee80c6"),
            new Pack("pkgz/zkqh7p", 2322584, "44ed54c04c95f968582465ead1180f22d34d89df7c5d1b6adbd17d77d588ba65")
    );

    private record Pack(String path, int size, String hexDigest) {
        String name() { return path.substring(5); }
    }

    private StockMvFixtureCache() {}

    static Path persistentRoot(File externalFiles, File internalFiles) throws IOException {
        Path base = internalFiles.toPath();
        if (externalFiles != null && Files.isDirectory(externalFiles.toPath()) &&
                Files.isWritable(externalFiles.toPath())) {
            base = externalFiles.toPath();
        }
        // The original Android PathResolver appends /files to either Context directory.
        final Path root = base.toRealPath().resolve("files");
        ensureDirectory(root);
        return root;
    }

    static synchronized int install(Path archive, Path root) throws IOException {
        if (!Files.isRegularFile(archive, NO_LINKS) || Files.size(archive) > MAX_ZIP_BYTES) {
            throw new IOException("Invalid private stock MV archive");
        }
        final Path staged = Files.createTempDirectory(root, ".stock-mv-fixture-");
        try {
            validateArchive(archive, staged);
            final List<Pack> pending = missingPacks(root);
            for (Pack pack : pending) {
                final Path destination = root.resolve(pack.path());
                ensureDirectory(destination.getParent());
                // This QA Activity runs the import before starting Unity. Serialize its imports
                // and recheck each destination before doing a same-filesystem atomic rename.
                if (Files.exists(destination, NO_LINKS)) {
                    throw new IOException("Existing original MV cache entry appeared during import");
                }
                Files.move(staged.resolve(pack.name()), destination, StandardCopyOption.ATOMIC_MOVE);
            }
            return pending.size();
        } finally {
            for (Pack pack : PACKS) Files.deleteIfExists(staged.resolve(pack.name()));
            Files.deleteIfExists(staged);
        }
    }

    static synchronized void installEditedTimeline(Path input, Path root) throws IOException {
        final Pack pack = new Pack("pkgm/mvqa23", 486792,
                "a27164a2ab59f71b8458d141de53cf0ce7b26343da61eb21c65965c00093191b");
        if (!Files.isRegularFile(input, NO_LINKS) || Files.size(input) != pack.size()) {
            throw new IOException("Invalid edited MV fixture");
        }
        final Path destination = root.resolve(pack.path());
        ensureDirectory(destination.getParent());
        if (Files.exists(destination, NO_LINKS)) {
            if (!Files.isRegularFile(destination, NO_LINKS)) throw new IOException("Conflicting edited MV fixture");
            try (InputStream source = Files.newInputStream(destination)) {
                verify(source, null, pack);
            }
            return;
        }
        final Path staged = Files.createTempFile(destination.getParent(), ".edited-mv-", ".tmp");
        try {
            try (InputStream source = Files.newInputStream(input); OutputStream output = Files.newOutputStream(staged)) {
                verify(source, output, pack);
            }
            Files.move(staged, destination, StandardCopyOption.ATOMIC_MOVE);
        } finally {
            Files.deleteIfExists(staged);
        }
    }

    private static void validateArchive(Path archive, Path staged) throws IOException {
        try (ZipFile zip = new ZipFile(archive.toFile())) {
            if (zip.size() != PACKS.size()) throw new IOException("Incomplete stock MV archive");
            final Set<String> seen = new HashSet<>();
            final Enumeration<? extends ZipEntry> entries = zip.entries();
            while (entries.hasMoreElements()) {
                final ZipEntry entry = entries.nextElement();
                final Pack pack = PACKS.stream().filter(item -> item.path().equals(entry.getName()))
                        .findFirst().orElseThrow(() -> new IOException("Unknown original MV cache entry"));
                if (!seen.add(pack.path()) || entry.isDirectory() || entry.getSize() != pack.size()) {
                    throw new IOException("Invalid original MV cache entry");
                }
                try (InputStream input = zip.getInputStream(entry);
                     OutputStream output = Files.newOutputStream(staged.resolve(pack.name()))) {
                    verify(input, output, pack);
                }
            }
        }
    }

    private static List<Pack> missingPacks(Path root) throws IOException {
        final List<Pack> pending = new ArrayList<>();
        for (Pack pack : PACKS) {
            final Path original = root.resolve(pack.path());
            final Path parent = original.getParent();
            if (Files.exists(parent, NO_LINKS) && !Files.isDirectory(parent, NO_LINKS)) {
                throw new IOException("Existing original MV cache folder conflicts with the fixture");
            }
            if (!Files.exists(original, NO_LINKS)) {
                pending.add(pack);
                continue;
            }
            if (!Files.isRegularFile(original, NO_LINKS) || Files.size(original) != pack.size()) {
                throw new IOException("Existing original MV cache entry conflicts with the fixture");
            }
            try (InputStream input = Files.newInputStream(original)) {
                verify(input, null, pack);
            }
        }
        return pending;
    }

    private static void ensureDirectory(Path path) throws IOException {
        if (!Files.exists(path, NO_LINKS)) Files.createDirectory(path);
        if (!Files.isDirectory(path, NO_LINKS)) throw new IOException("Invalid original MV cache folder");
    }

    private static void verify(InputStream input, OutputStream output, Pack pack) throws IOException {
        final MessageDigest hash;
        try {
            hash = MessageDigest.getInstance("SHA-256");
        } catch (NoSuchAlgorithmException unavailable) {
            throw new AssertionError(unavailable);
        }
        final byte[] buffer = new byte[64 * 1024];
        int total = 0;
        int read;
        while ((read = input.read(buffer)) != -1) {
            if (read > pack.size() - total) throw new IOException("Original MV cache entry exceeded its size");
            total += read;
            hash.update(buffer, 0, read);
            if (output != null) output.write(buffer, 0, read);
        }
        final byte[] expected = new byte[32];
        for (int i = 0; i < expected.length; ++i) {
            expected[i] = (byte) Integer.parseInt(pack.hexDigest().substring(2 * i, 2 * i + 2), 16);
        }
        if (total != pack.size() || !Arrays.equals(hash.digest(), expected)) {
            throw new IOException("Original MV cache entry failed verification");
        }
    }
}
