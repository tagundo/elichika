package com.tagundo.elichika

import android.content.Context
import java.io.IOException
import java.nio.channels.FileChannel
import java.nio.file.FileAlreadyExistsException
import java.nio.file.Files
import java.nio.file.LinkOption.NOFOLLOW_LINKS
import java.nio.file.Path
import java.nio.file.StandardOpenOption.READ
import java.nio.file.StandardOpenOption.WRITE
import java.nio.file.attribute.PosixFilePermissions
import java.util.concurrent.ConcurrentHashMap
import java.util.function.BooleanSupplier

internal object NativeMvStockCatalog {
    private const val FOLDER = "native-mv-preview-stock"
    private const val LEASE = ".lease"
    private const val ORPHAN_AGE_MS = 24 * 60 * 60 * 1000L
    private const val RETAIN_RECENT = 4
    private val tokenPattern = Regex("[a-f0-9]{32}")
    private val directoryMode = PosixFilePermissions.fromString("rwx------")
    private val fileMode = PosixFilePermissions.fromString("rw-------")
    private val inProcess = ConcurrentHashMap.newKeySet<Path>()

    private fun root(context: Context): Path = context.filesDir.toPath().toRealPath().resolve(FOLDER)

    private fun isPrivateDirectory(path: Path): Boolean =
        Files.isDirectory(path, NOFOLLOW_LINKS) && path.toRealPath() == path &&
            Files.getPosixFilePermissions(path, NOFOLLOW_LINKS) == directoryMode

    private fun checkToken(token: String) {
        if (!tokenPattern.matches(token)) throw IOException("Invalid stock MV catalog generation")
    }

    fun <T> prepare(context: Context, token: String, cancelled: BooleanSupplier, work: (Path) -> T): T {
        checkToken(token)
        if (cancelled.asBoolean) throw IOException("Stock MV catalog preparation cancelled")
        val root = root(context)
        try {
            Files.createDirectory(root, PosixFilePermissions.asFileAttribute(directoryMode))
        } catch (_: FileAlreadyExistsException) {
            // The same app uses this parent across preview generations.
        }
        if (!isPrivateDirectory(root)) throw IOException("Invalid private stock MV directory")
        pruneOrphans(root)
        val generation = root.resolve(token)
        if (!inProcess.add(generation)) throw IOException("Stock MV catalog generation is already in use")
        var created = false
        var completed = false
        try {
            Files.createDirectory(generation, PosixFilePermissions.asFileAttribute(directoryMode))
            created = true
            val lease = Files.createFile(generation.resolve(LEASE), PosixFilePermissions.asFileAttribute(fileMode))
            FileChannel.open(lease, READ, WRITE, NOFOLLOW_LINKS).use { channel ->
                // Go also holds a shared POSIX lock while its private catalog is active.
                val guard = channel.tryLock(0, Long.MAX_VALUE, true)
                    ?: throw IOException("Stock MV catalog generation is unavailable")
                guard.use {
                    if (cancelled.asBoolean) throw IOException("Stock MV catalog preparation cancelled")
                    val result = work(generation.resolve("gl"))
                    completed = !cancelled.asBoolean
                    return result
                }
            }
        } finally {
            inProcess.remove(generation)
            if (created && !completed) release(context, token)
        }
    }

    private fun pruneOrphans(root: Path) {
        val generations = Files.newDirectoryStream(root).use { entries ->
            entries.filter { tokenPattern.matches(it.fileName.toString()) && Files.isDirectory(it, NOFOLLOW_LINKS) }
                .mapNotNull { path ->
                    runCatching { path to Files.getLastModifiedTime(path, NOFOLLOW_LINKS).toMillis() }.getOrNull()
                }
                .sortedByDescending { it.second }
        }
        val old = System.currentTimeMillis() - ORPHAN_AGE_MS
        for ((index, entry) in generations.withIndex()) {
            if (index >= RETAIN_RECENT || entry.second < old) releaseGeneration(entry.first)
        }
    }

    fun release(context: Context, token: String): Boolean = runCatching {
        checkToken(token)
        val root = root(context)
        if (Files.notExists(root, NOFOLLOW_LINKS)) return@runCatching true
        isPrivateDirectory(root) && releaseGeneration(root.resolve(token))
    }.getOrDefault(false)

    private fun releaseGeneration(generation: Path): Boolean {
        // Closing another descriptor to the same inode can release a POSIX
        // record lock held by this JVM, even when its own lock attempt fails.
        if (!inProcess.add(generation)) return false
        return try {
            runCatching {
                if (Files.notExists(generation, NOFOLLOW_LINKS)) return@runCatching true
                if (!isPrivateDirectory(generation)) return@runCatching false
                val lease = generation.resolve(LEASE)
                if (Files.notExists(lease, NOFOLLOW_LINKS)) return@runCatching Files.deleteIfExists(generation)
                if (!Files.isRegularFile(lease, NOFOLLOW_LINKS) ||
                    Files.getPosixFilePermissions(lease, NOFOLLOW_LINKS) != fileMode
                ) return@runCatching false
                FileChannel.open(lease, READ, WRITE, NOFOLLOW_LINKS).use { channel ->
                    val guard = channel.tryLock() ?: return@runCatching false
                    guard.use {
                        Files.walk(generation).use { paths ->
                            paths.sorted(Comparator.reverseOrder()).forEach { Files.delete(it) }
                        }
                    }
                }
                true
            }.getOrDefault(false)
        } finally {
            inProcess.remove(generation)
        }
    }
}
