// Gradle settings for the standalone elichika Android server app.
//
// This module lives inside the elichika repo (see android/README.md) so the
// app is versioned together with the server: a server change and the app that
// ships it land in the same commit. The actual server binary (libelichika.so),
// the bundled data payload and the embedded Python sources are assembled by CI
// (.github/workflows/android.yml) before `gradle assembleDebug` runs.

pluginManagement {
    repositories {
        google()
        // Use Google's Maven Central mirror on the trial workers. Keep the
        // Chaquopy group exclusive to Central and use the same pinned versions.
        val central = maven("https://maven-central.storage-download.googleapis.com/maven2/")
        exclusiveContent {
            forRepositories(central)
            filter { includeGroup("com.chaquo.python") }
        }
        gradlePluginPortal()
    }
}

dependencyResolutionManagement {
    repositoriesMode.set(RepositoriesMode.PREFER_SETTINGS)
    repositories {
        google()
        maven("https://maven-central.storage-download.googleapis.com/maven2/")
    }
}

rootProject.name = "elichika-android"
include(":app")
