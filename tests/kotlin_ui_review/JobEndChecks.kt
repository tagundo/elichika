package com.tagundo.elichika

private fun check(condition: Boolean, message: String) {
    if (!condition) throw AssertionError(message)
}

fun main() {
    // A job that exits with an error is never reported as finished.
    for (code in listOf(1, 2, 127, 137, -1, 255)) {
        check(JobEnd.of(stoppedByUser = false, exitCode = code) == JobEnd.FAILED, "exit code $code must read as failed")
    }
    check(JobEnd.of(stoppedByUser = false, exitCode = 0) == JobEnd.DONE, "exit code 0 must read as finished")
    // Stopping a job kills its process, so the exit code is not zero: that is the user's own stop, not a failure.
    for (code in listOf(0, 1, 137, 143)) {
        check(JobEnd.of(stoppedByUser = true, exitCode = code) == JobEnd.STOPPED, "a stopped job (code $code) must read as stopped")
    }
    check(JobEnd.values().size == 3, "every way a job ends has its own text")
    println("ANDROID_JOB_END_CHECKS_PASS")
}
