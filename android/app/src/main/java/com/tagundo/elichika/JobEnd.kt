package com.tagundo.elichika

/** How a one-shot job (download, rebuild, repair, reset) ended, as it is told to the user. */
internal enum class JobEnd {
    /** The user stopped it: neither "finished" nor "failed", whatever the exit code was. */
    STOPPED,
    DONE,
    FAILED;

    companion object {
        fun of(stoppedByUser: Boolean, exitCode: Int): JobEnd = when {
            stoppedByUser -> STOPPED
            exitCode == 0 -> DONE
            else -> FAILED
        }
    }
}
