"""Costume preview in the running game: rules, provider, manifest and texts.

The Kotlin rules have no Android classes and run as they are; the bridge and the
provider run against small doubles of the Android classes they use. Set
KOTLIN_UPGRADE_QA_TOOLS to an existing Kotlin 1.9.24 compiler/deps directory, as
for test_android_payload_upgrade.py; no dependency is downloaded here.
"""
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest
import xml.etree.ElementTree as ET


ROOT = Path(__file__).resolve().parents[1]
MAIN = ROOT / 'android/app/src/main'
KOTLIN = MAIN / 'java/com/tagundo/elichika'
ANDROID = '{http://schemas.android.com/apk/res/android}'
GAME = 'com.klab.lovelive.allstars.global'
RELEASE_CERTIFICATE = 'fed020601692d2e759286831ad229f0c8e4562a8e90f9067d7472fa5fc99f930'
DOUBLES = {
    'Content.kt': r'''
package android.content
import android.content.pm.ApplicationInfo
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Bundle
import android.os.ParcelFileDescriptor
import java.io.File
class ContentResolver
class ContentValues
object Intent { const val FLAG_GRANT_READ_URI_PERMISSION=1; const val FLAG_GRANT_PREFIX_URI_PERMISSION=128 }
open class Context(root: File, val packageManager: PackageManager, uid: Int) {
    companion object { const val MODE_PRIVATE=0 }
    val applicationContext: Context get() = this
    val packageName = "com.tagundo.elichika"
    val applicationInfo = ApplicationInfo(uid)
    val contentResolver = ContentResolver()
    val filesDir = File(root, "files").apply { mkdirs() }
    val cacheDir = File(root, "cache").apply { mkdirs() }
    val grants = java.util.concurrent.ConcurrentHashMap<String, String>()
    private val preferences = SharedPreferences()
    fun getSharedPreferences(name: String, mode: Int): SharedPreferences { check(name=="live_costume" && mode==MODE_PRIVATE); return preferences }
    fun grantUriPermission(name: String, uri: Uri, flags: Int) { check(flags==129); grants[name]="$uri read+prefix" }
    fun revokeUriPermission(name: String, uri: Uri, flags: Int) { check(flags==1); grants.remove(name) }
}
class SharedPreferences {
    private val values = java.util.concurrent.ConcurrentHashMap<String, String>()
    fun getString(name: String, otherwise: String?): String? = values[name] ?: otherwise
    fun edit() = Editor()
    inner class Editor {
        private val changes = mutableMapOf<String, String>()
        fun putString(name: String, value: String) = apply { changes[name]=value }
        fun commit(): Boolean { values.putAll(changes); return true }
    }
}
abstract class ContentProvider {
    var context: Context? = null
    abstract fun onCreate(): Boolean
    open fun call(method: String, arg: String?, extras: Bundle?): Bundle? = null
    open fun openFile(uri: Uri, mode: String): ParcelFileDescriptor? = null
    abstract fun query(uri: Uri, projection: Array<String>?, selection: String?, args: Array<String>?, order: String?): android.database.Cursor?
    abstract fun getType(uri: Uri): String?
    abstract fun insert(uri: Uri, values: ContentValues?): Uri?
    abstract fun delete(uri: Uri, selection: String?, args: Array<String>?): Int
    abstract fun update(uri: Uri, values: ContentValues?, selection: String?, args: Array<String>?): Int
}
''',
    'Packages.kt': r'''
package android.content.pm
class ApplicationInfo(val uid: Int)
class PackageInfo(val firstInstallTime: Long)
class PackageManager {
    class NameNotFoundException : Exception()
    companion object { const val CERT_INPUT_SHA256=1 }
    val uids = java.util.concurrent.ConcurrentHashMap<String, Int>()
    val releaseSigned: MutableSet<Int> = java.util.concurrent.ConcurrentHashMap.newKeySet()
    fun getPackageUid(name: String, flags: Int): Int = uids[name] ?: throw NameNotFoundException()
    fun getPackageInfo(name: String, flags: Int) = PackageInfo(5)
    fun hasSigningCertificate(uid: Int, certificate: ByteArray, type: Int): Boolean {
        check(type==CERT_INPUT_SHA256 && certificate.joinToString("") { "%02x".format(it) }=="@CERTIFICATE@")
        return uid in releaseSigned
    }
}
'''.replace('@CERTIFICATE@', RELEASE_CERTIFICATE),
    'Uri.kt': r'''
package android.net
class Uri private constructor(private val value: java.net.URI) {
    companion object { @JvmStatic fun parse(text: String) = Uri(java.net.URI(text)) }
    val encodedPath: String? get() = value.rawPath
    val encodedQuery: String? get() = value.rawQuery
    val encodedFragment: String? get() = value.rawFragment
    override fun toString() = value.toString()
}
''',
    'Os.kt': r'''
package android.os
import java.io.File
object Binder { @Volatile var caller=0; @JvmStatic fun getCallingUid()=caller }
object SystemClock { @JvmStatic fun elapsedRealtime()=System.nanoTime()/1_000_000 }
class Looper private constructor() {
    companion object {
        private val main=Looper()
        @Volatile var onMain=false
        @JvmStatic fun getMainLooper()=main
        @JvmStatic fun myLooper()=if (onMain) main else null
    }
}
class Bundle {
    private val values=HashMap<String, Any?>()
    fun putInt(name: String, value: Int) { values[name]=value }
    fun putLong(name: String, value: Long) { values[name]=value }
    fun putBoolean(name: String, value: Boolean) { values[name]=value }
    fun putString(name: String, value: String?) { values[name]=value }
    fun getInt(name: String)=values[name] as? Int ?: 0
    fun getLong(name: String)=values[name] as? Long ?: 0L
    fun getBoolean(name: String)=values[name] as? Boolean ?: false
    fun getString(name: String)=values[name] as? String
}
class ParcelFileDescriptor(val file: File, val readOnly: Boolean) {
    companion object {
        const val MODE_READ_ONLY=0x10000000
        @JvmStatic fun open(file: File, mode: Int): ParcelFileDescriptor {
            if (!file.isFile) throw java.io.FileNotFoundException(file.path)
            return ParcelFileDescriptor(file, mode==MODE_READ_ONLY)
        }
    }
}
''',
    'Settings.kt': r'''
package android.provider
object Settings { object Global {
    const val BOOT_COUNT="boot_count"
    @JvmStatic fun getInt(resolver: android.content.ContentResolver, name: String, otherwise: Int)=if (name==BOOT_COUNT) 3 else otherwise
} }
''',
    'Log.kt': 'package android.util\nobject Log { @JvmStatic fun w(tag: String, text: String, error: Throwable): Int = throw error }\n',
    'Cursor.kt': 'package android.database\ninterface Cursor\n',
}


def strings(folder):
    return {node.get('name'): node.text for node in ET.parse(MAIN / f'res/{folder}/strings.xml').getroot()}


class LiveCostumeSourceTests(unittest.TestCase):
    def test_provider_is_closed_and_only_grants_uris(self):
        manifest = ET.parse(MAIN / 'AndroidManifest.xml').getroot()
        providers = manifest.findall('application/provider')
        self.assertEqual([provider.get(ANDROID + 'name') for provider in providers],
                         ['.LiveCostumeProvider', 'androidx.core.content.FileProvider'])
        share = providers[1]
        self.assertEqual(share.get(ANDROID + 'exported'), 'false')
        self.assertEqual(share.get(ANDROID + 'grantUriPermissions'), 'true')
        self.assertEqual(share.get(ANDROID + 'authorities'), '${applicationId}.sharedlog')
        self.assertEqual(share.find('meta-data').get(ANDROID + 'resource'), '@xml/shared_log')
        paths = ET.parse(MAIN / 'res/xml/shared_log.xml').getroot()
        self.assertEqual([(p.tag, p.get('path')) for p in paths], [('cache-path', 'shared-log/')])
        self.assertEqual({key.replace(ANDROID, ''): value for key, value in providers[0].attrib.items()}, {
            'name': '.LiveCostumeProvider', 'authorities': 'com.tagundo.elichika.livecostume',
            'exported': 'false', 'grantUriPermissions': 'true'})
        # Without this entry Android 11 and later would call the installed game "missing".
        self.assertIn(GAME, [node.get(ANDROID + 'name') for node in manifest.findall('queries/package')])

    def test_both_apps_are_pinned_to_the_release_key(self):
        source = (KOTLIN / 'LiveCostume.kt').read_text()
        self.assertEqual(re.findall(r'"([0-9a-f]{64})"', source), [RELEASE_CERTIFICATE])
        self.assertIn(f'"{GAME}"', source)

    def test_only_the_settings_dialog_can_switch_it_on(self):
        callers = [path.name for path in sorted(KOTLIN.glob('*.kt')) if re.search(r'LiveCostume\.switchOn\(', path.read_text())]
        self.assertEqual(callers, ['LiveCostumeSetting.kt'])
        for path in (MAIN / 'python/elichika_launch.py', KOTLIN / 'AndroidServerController.kt'):
            self.assertNotIn('switchOn', path.read_text())
        self.assertNotRegex((KOTLIN / 'LiveCostume.kt').read_text(), r'@JvmStatic\s+(internal\s+)?fun switchO')

    def test_texts_exist_in_all_supported_ui_languages(self):
        source = (KOTLIN / 'LiveCostumeSetting.kt').read_text() + (KOTLIN / 'MainActivity.kt').read_text()
        used = set(re.findall(r'R\.string\.((?:settings_)?live_costume\w*)', source))
        reports = re.search(r'val REPORTS = listOf\((.*?)\)', (KOTLIN / 'LiveCostumeRules.kt').read_text(), re.S).group(1)
        for code in re.findall(r'"(\w+)"', reports):
            self.assertIn(f'live_costume_report_{code}', used)
        english = strings('values')
        for folder in ('values', 'values-ko', 'values-ja'):
            texts = strings(folder)
            named = {name for name in texts if 'live_costume' in name}
            self.assertEqual(named, used, folder)
            for name in used:
                self.assertEqual(re.findall(r'%\d\$\w', texts[name]), re.findall(r'%\d\$\w', english[name]), f'{folder}: {name}')


class LiveCostumeKotlinTests(unittest.TestCase):
    def test_rules_bridge_and_provider(self):
        configured = os.environ.get('KOTLIN_UPGRADE_QA_TOOLS')
        if not configured:
            self.skipTest('Kotlin host compiler not configured; Android build compiles these sources in CI')
        java = os.environ.get('KOTLIN_UPGRADE_QA_JAVA', 'java')
        jars = list(Path(configured).glob('*.jar'))
        compiler = os.pathsep.join(map(str, jars))
        runtime = os.pathsep.join(str(p) for p in jars if p.name.startswith(('kotlin-stdlib-', 'annotations-', 'json-')))
        with tempfile.TemporaryDirectory(prefix='kotlin-live-costume-', dir=os.environ.get('KOTLIN_UPGRADE_QA_TMP')) as directory:
            temporary = Path(directory)
            sources = [str(KOTLIN / name) for name in ('LiveCostumeRules.kt', 'LiveCostume.kt', 'LiveCostumeProvider.kt')]
            sources += [str(ROOT / 'tests/kotlin_live_costume' / name) for name in ('HostChecks.kt', 'ProviderChecks.kt')]
            for name, content in DOUBLES.items():
                path = temporary / name
                path.write_text(content)
                sources.append(str(path))
            output = temporary / 'checks.jar'
            compiled = subprocess.run([java, '-cp', compiler, 'org.jetbrains.kotlin.cli.jvm.K2JVMCompiler',
                '-no-stdlib', '-no-reflect', '-jvm-target', '17', '-classpath', runtime, '-d', str(output), *sources],
                text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=90)
            self.assertEqual(compiled.returncode, 0, compiled.stdout)
            checked = subprocess.run([java, '-cp', str(output) + os.pathsep + runtime,
                'com.tagundo.elichika.HostChecksKt', str(temporary)],
                text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
            self.assertEqual(checked.returncode, 0, checked.stdout)
            self.assertIn('LIVE_COSTUME_RULES_PASS', checked.stdout)
            self.assertIn('LIVE_COSTUME_PROVIDER_PASS', checked.stdout)


if __name__ == '__main__':
    unittest.main()
