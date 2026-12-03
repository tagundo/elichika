package com.tagundo.elichika

internal enum class ArchiveGlLanguage(val code: String, val label: String?) {
    ENGLISH("en", "English (EN)"),
    KOREAN("ko", "한국어 (KO)"),
    TRADITIONAL_CHINESE("zh", "繁體中文 (ZH)"),
    ALL("all", null);

    companion object {
        fun forAppLanguage(language: String): ArchiveGlLanguage =
            entries.firstOrNull { it.code == language } ?: ENGLISH
    }
}

internal enum class ArchiveDownloadScope(
    val region: String,
    val platform: String,
    val label: Int
) {
    GL_ANDROID("gl", "android", R.string.archive_scope_gl_android),
    GL_IOS("gl", "ios", R.string.archive_scope_gl_ios),
    GL_BOTH("gl", "both", R.string.archive_scope_gl_both),
    JP_ANDROID("jp", "android", R.string.archive_scope_jp_android),
    JP_IOS("jp", "ios", R.string.archive_scope_jp_ios),
    JP_BOTH("jp", "both", R.string.archive_scope_jp_both),
    ALL("both", "both", R.string.archive_scope_all);

    val hasGlLanguageChoice: Boolean
        get() = region == "gl"

    fun command(glLanguage: ArchiveGlLanguage): List<String> {
        val language = when (region) {
            "gl" -> glLanguage.code
            "jp" -> "ja"
            else -> "all"
        }
        return listOf("download_archive_profile", region, platform, language, "--missing")
    }
}
