package com.tagundo.elichika

import android.Manifest
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Bitmap
import android.os.Build
import android.os.Environment
import android.os.SystemClock
import android.view.InputDevice
import android.view.MotionEvent
import android.view.View
import android.view.ViewGroup
import android.webkit.WebView
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.google.android.material.tabs.TabLayout
import org.json.JSONArray
import org.json.JSONObject
import org.json.JSONTokener
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import java.io.ByteArrayInputStream
import java.io.File
import java.net.HttpURLConnection
import java.net.URL
import java.security.MessageDigest
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicReference
import java.util.zip.ZipInputStream

/** Real embedded Python, serialized Unity output and native WebGL; original neutral geometry only. */
@RunWith(AndroidJUnit4::class)
class ViewerPersistenceTest {
    @Test
    fun mixedNodeAndMeshEditsSaveReloadAndRebuildWithoutAccumulating() {
        val instrumentation = InstrumentationRegistry.getInstrumentation()
        val context = instrumentation.targetContext
        val neutralBytes = instrumentation.context.assets.open("viewer_persistence.unity").use { it.readBytes() }
        val bytes = instrumentation.context.assets.open("viewer_persistence_fractional.zip").use { it.readBytes() }
        val source = File(context.filesDir, "viewer-persistence-qa-${System.nanoTime()}.zip")
        val preferences = context.getSharedPreferences("elichika", Context.MODE_PRIVATE)
        val hadGuide = preferences.contains("seen_guide")
        val seenGuide = preferences.getBoolean("seen_guide", false)
        var activity: MainActivity? = null
        var browser: WebView? = null
        try {
            grantPermissions(context)
            assertGameStopped()
            File(context.cacheDir, "viewer-persistence-report.json").delete()
            File(context.cacheDir, "viewer-persistence.png").delete()
            File(context.cacheDir, "costume-transplant-picker.png").delete()
            assertEquals("The APK must package the audited original neutral persistence fixture",
                "0536f659457f2a6df0f3fb7451aa449b65720735c54e571b5204fd6d6602aee1", sha256(neutralBytes))
            assertEquals("Use the fixed separate synthetic fractional ZIP without altering the original Unity fixture",
                "ed4eab70d111789b90abe2cab1fadf7640afb9610b96c613f5b87ff256275611", sha256(bytes))
            val member = ZipInputStream(ByteArrayInputStream(bytes)).use { zip ->
                assertEquals("분수 의상.unity", zip.nextEntry.name)
                val content = zip.readBytes()
                assertTrue("The ZIP must contain only its audited neutral Unity model", zip.nextEntry == null)
                content
            }
            assertEquals("The fractional position/rotation must come from the serialized Unity member",
                "d468e330e747001096092e33d8bc8e9191096d5c66b9f5723b9f76792e4c23b3", sha256(member))
            source.writeBytes(bytes)
            preferences.edit().putBoolean("seen_guide", true).commit()
            val launched = instrumentation.startActivitySync(
                Intent(context, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            ) as MainActivity
            activity = launched
            instrumentation.runOnMainSync { NativeTabsQa.tab(launched, MainActivity.TAB_MODEL_VIEWER).select() }
            val webView = waitForWebView(launched)
            browser = webView
            waitForDom(webView, "the packaged persistent editing UI") {
                "return JSON.stringify({ok:typeof openModelViewer==='function'&&!!window.THREE&&" +
                    "!!window.ModelViewer&&typeof ModelViewer.getAuthoringState==='function'&&" +
                    "typeof ModelViewer.restoreAuthoringState==='function'&&" +
                    "!!document.getElementById('viewer-save')});"
            }
            val helper = instrumentation.context.assets.open("viewer_rig_qa.js").bufferedReader().use { it.readText() }
            run(webView, helper)
            run(webView, "if(document.getElementById('viewer-auto-face').checked)document.getElementById('viewer-auto-face').click();")
            open(webView, source.absolutePath)
            val sourceThigh = thighTransform(webView)
            val baseline = vertices(webView)
            assertBoneScale(webView, "LeftUpLeg", doubleArrayOf(1.3, .9, 1.0))

            // The real neutral clip writes the thigh scale. Authoring and
            // animation-order checks must visibly expose that difference.
            input(webView, "viewer-motion", "Neutral MV scale override")
            input(webView, "viewer-edit-evaluation", "animation")
            waitForBoneScale(webView, "LeftUpLeg", doubleArrayOf(1.0, 1.0, 1.0))
            input(webView, "viewer-edit-evaluation", "authoring")
            waitForBoneScale(webView, "LeftUpLeg", doubleArrayOf(1.3, .9, 1.0))
            input(webView, "viewer-motion", "")
            run(webView, "document.getElementById('viewer-body-adjustments').open=true;document.getElementById('viewer-node-editor').open=true;")

            clickVisible(webView, "viewer-editor-mesh-tab")
            assertEditorGroup(webView, "mesh")
            boneInput(webView, "LeftUpLeg", "scale", "Y", 1.234567)
            input(webView, "viewer-save-method", "mesh")
            val meshEdit = evaluate(webView, "return JSON.stringify(ModelViewer.getAuthoringState());").getJSONArray("edits")
            assertEquals(1, meshEdit.length())
            clickVisible(webView, "viewer-editor-node-tab")
            assertEditorGroup(webView, "node")
            assertEquals("Switching editing areas must not change the existing mesh edit", meshEdit.toString(),
                evaluate(webView, "return JSON.stringify(ModelViewer.getAuthoringState());").getJSONArray("edits").toString())
            boneInput(webView, "BreastSize", "scale", "Z", 1.15)
            input(webView, "viewer-save-method", "node")
            val authoring = evaluate(webView, "return JSON.stringify(ModelViewer.getAuthoringState());")
            assertEquals("Exactly the edited body nodes must be exported", 2, authoring.getJSONArray("edits").length())
            val methods = (0 until authoring.getJSONArray("edits").length()).map {
                authoring.getJSONArray("edits").getJSONObject(it).getString("method")
            }.toSet()
            assertEquals("The native flow must exercise both persistent backends", setOf("mesh", "node"), methods)
            clickVisible(webView, "viewer-editor-mesh-tab")
            run(webView, "ViewerRigQa.input('viewer-node',ViewerRigQa.nodeId('LeftUpLeg'),'change');")
            val fractionalValidation = fractionalSaveState(webView)
            val intended = vertices(webView)
            assertTrue("Body editing must change the application's actual deformed skin", maxDifference(baseline, intended) > .01)

            // An animated pose is a viewing choice, not an extra saved body edit.
            input(webView, "viewer-motion", "Neutral MV scale override")
            input(webView, "viewer-time", ".75", "input")
            val whileAnimated = evaluate(webView, "return JSON.stringify(ModelViewer.getAuthoringState());")
            assertEquals("Animation and playhead must not contaminate persistent edits",
                authoring.getJSONArray("edits").toString(), whileAnimated.getJSONArray("edits").toString())
            input(webView, "viewer-motion", "")

            val nativeNavigation = exerciseNativeAssetNavigation(launched, webView, authoring)
            val first = save(webView)
            val outputFiles = checkOutputs(first, source)
            val recipeFile = File(first.getString("recipePath"))
            val recipe = JSONObject(recipeFile.readText())
            assertTrue("The server must write a nonempty portable recipe", recipe.length() > 0)
            assertTrue("Saving must preserve the source bundle byte for byte", source.readBytes().contentEquals(bytes))
            openSaved(webView, first)
            val savedThigh = thighTransform(webView)
            assertThighTransformPreserved(sourceThigh, savedThigh)
            val reloaded = vertices(webView)
            assertTrue("The serialized output must reproduce the intended deformed skin",
                maxDifference(intended, reloaded) < 2e-5)
            assertBoneScale(webView, "BreastSize", doubleArrayOf(1.0, 1.0, 1.15))
            assertEquals("A freshly opened output must not retain unsaved edits", 0,
                evaluate(webView, "return JSON.stringify(ModelViewer.getAuthoringState());").getJSONArray("edits").length())

            // First use the product's re-edit action to open its preserved
            // original and restore the edits, rather than rebaking the output.
            val previous = evaluate(webView, "return JSON.stringify({id:ModelViewer.getState().modelId});").getString("id")
            clickVisible(webView, "viewer-reedit-original")
            waitForNewModel(webView, previous, first.getJSONArray("originalPaths"))
            waitForDom(webView, "the preserved original and its restored editor values") {
                "var s=ModelViewer.getState(),a=ModelViewer.getAuthoringState(),p=s.persistence;" +
                    "return JSON.stringify({ok:!p.busy&&p.status==='restored'&&a.edits.length===2,error:p.error||'',state:s});"
            }
            // Also read the portable recipe from disk and restore it through
            // the real API, after clearing the editor. This checks the saved
            // file rather than only the previous response kept by the UI.
            clickVisible(webView, "viewer-preview-reset")
            assertEquals(0, evaluate(webView, "return JSON.stringify(ModelViewer.getAuthoringState());").getJSONArray("edits").length())
            restore(webView, recipe)
            val restored = evaluate(webView, "return JSON.stringify(ModelViewer.getAuthoringState());")
            assertEquals("Portable recipe restore must recover the original absolute edits",
                authoring.getJSONArray("edits").toString(), restored.getJSONArray("edits").toString())
            val second = save(webView)
            checkOutputs(second, source)
            assertFalse("Every export must publish a new output rather than overwrite a prior result",
                first.getJSONArray("previewPaths").toString() == second.getJSONArray("previewPaths").toString())
            openSaved(webView, second)
            assertThighTransformPreserved(sourceThigh, thighTransform(webView))
            val rebuilt = vertices(webView)
            assertTrue("Rebuilding from the original must not accumulate another mesh transform",
                maxDifference(reloaded, rebuilt) < 2e-5)
            assertTrue("Repeated save and restore must preserve the original source", source.readBytes().contentEquals(bytes))
            assertTrue("The first completed output must remain available", outputFiles.all { it.isFile && it.length() > 0 })
            assertGameStopped()
            val modPackage = saveNamedModPackage(context, webView, second, authoring, source, bytes, intended, sourceThigh)
            val installedMod = addToGameAndRestartGo(launched, webView, authoring, source, bytes)
            val accessory = exerciseAccessoryUnclip(context, webView)
            val transplantPicker = exerciseTransplantPicker(launched, webView)
            val report = JSONObject().put("sourceSha256", sha256(bytes)).put("sourcePreserved", true)
                .put("originalNeutralFixtureSha256", sha256(neutralBytes)).put("unityMemberSha256", sha256(member))
                .put("fractionalZipValidation", fractionalValidation).put("sourceThighTransform", sourceThigh)
                .put("savedThighTransform", savedThigh).put("originalPositionAndRotationPreserved", true)
                .put("firstExport", first).put("secondExport", second).put("recipeRestored", true)
                .put("nodeAndMeshBackends", true).put("noAccumulation", true)
                .put("separateEditingAreas", true).put("switchingAreasPreservesEdits", true)
                .put("animationOrderComparison", true).put("animatedPoseExcludedFromExport", true)
                .put("baselineVertices", baseline).put("intendedVertices", intended)
                .put("reloadedVertices", reloaded).put("rebuiltVertices", rebuilt)
                .put("nativeAssetNavigation", nativeNavigation)
                .put("nativeAccessoryUnclip", accessory)
                .put("nativeTransplantPicker", transplantPicker)
                .put("namedInstallerModPackage", modPackage)
                .put("editingServerRemainedStopped", true)
                .put("actualAddToGame", installedMod).put("gameServerRemainedStopped", false)
            File(context.cacheDir, "viewer-persistence-report.json").writeText(report.toString(2))
            instrumentation.waitForIdleSync()
            val screenshot = instrumentation.uiAutomation.takeScreenshot()
            screenshot?.let { bitmap ->
                File(context.cacheDir, "viewer-persistence.png").outputStream().use {
                    assertTrue(bitmap.compress(Bitmap.CompressFormat.PNG, 100, it))
                }
                bitmap.recycle()
            }
            println("VIEWER_PERSISTENCE_REPORT=$report")
        } finally {
            browser?.let { runCatching { run(it, "if(window.ViewerRigQa)ViewerRigQa.dispose();") } }
            instrumentation.runOnMainSync { activity?.finish() }
            source.delete()
            preferences.edit().apply { if (hadGuide) putBoolean("seen_guide", seenGuide) else remove("seen_guide") }.commit()
        }
    }

    @Test
    fun partialCostumeHierarchyAndNativeModelUVSelectionSaveExactSourceFaces() {
        val instrumentation = InstrumentationRegistry.getInstrumentation()
        val context = instrumentation.targetContext
        val assets = instrumentation.context.assets
        val targetBytes = assets.open("viewer_part_target.unity").use { it.readBytes() }
        val donorBytes = assets.open("viewer_part_donor.unity").use { it.readBytes() }
        assertEquals("fe6f3c7749f116faad61152ee6f76978a4200e409dd5c0c577ce505a33f3a7f8", sha256(targetBytes))
        assertEquals("de4e0e267f9435f626b0a1e7d556375f6fe2d12a7da22227ce7dbd373fd42d89", sha256(donorBytes))
        val source = File(context.filesDir, "viewer-part-target-${System.nanoTime()}.unity")
        val donor = File(context.filesDir, "viewer-part-donor-${System.nanoTime()}.unity")
        val preferences = context.getSharedPreferences("elichika", Context.MODE_PRIVATE)
        val hadGuide = preferences.contains("seen_guide")
        val seenGuide = preferences.getBoolean("seen_guide", false)
        var activity: MainActivity? = null
        var browser: WebView? = null
        val nativeInputs = JSONArray()
        var lastPartObservation: JSONObject? = null
        try {
            grantPermissions(context)
            assertGameStopped()
            File(context.cacheDir, "model-viewer-part-selection-report.json").delete()
            File(context.cacheDir, "model-viewer-part-selection.png").delete()
            source.writeBytes(targetBytes); donor.writeBytes(donorBytes)
            preferences.edit().putBoolean("seen_guide", true).commit()
            val launched = instrumentation.startActivitySync(Intent(context, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) as MainActivity
            activity = launched
            instrumentation.runOnMainSync { NativeTabsQa.tab(launched, MainActivity.TAB_MODEL_VIEWER).select() }
            val webView = waitForWebView(launched)
            browser = webView
            waitForDom(webView, "the actual partial graft interface") {
                "return JSON.stringify({ok:typeof openModelViewer==='function'&&!!window.THREE&&!!window.ModelViewer&&!!document.getElementById('viewer-part-transplant')});"
            }
            run(webView, assets.open("viewer_rig_qa.js").bufferedReader().use { it.readText() })
            run(webView, "document.getElementById('viewer-auto-face').checked=false;openModelViewer([" + JSONObject.quote(source.absolutePath) + "]);")
            waitForDom(webView, "the original serialized 60-vertex target and framebuffer") {
                "var s=ModelViewer.getState(),p=s.loaded?ModelViewer.renderProbe(33):{ready:false};return JSON.stringify({ok:s.loaded&&!s.loading&&" +
                    "s.stats.meshes===1&&s.stats.vertices===60&&s.stats.triangles===20&&s.stats.textures===1&&" +
                    "p.ready&&p.nonBackgroundSamples>0&&p.glError===0,error:s.error,state:s,probe:p});"
            }
            run(webView, "if(ModelViewer.getState().layout.expanded)document.getElementById('viewer-expand').click();")
            // Native focus may restore the previously focused toolbar's scroll.
            // Finish that before the helper measures donor canvas coordinates.
            instrumentation.runOnMainSync { webView.requestFocus() }
            instrumentation.waitForIdleSync()
            val paths = JSONObject().put("sourcePath", source.absolutePath).put("donorPath", donor.absolutePath)
            val helper = assets.open("viewer_part_selection_qa.js").bufferedReader().use { it.readText() }
            run(webView, helper + ";window.__nativePartQa={pending:true};NativePartQa.run(" + paths.toString() + ")" +
                ".then(function(result){window.__nativePartQa={pending:false,result:result};},function(error){window.__nativePartQa={pending:false,error:String(error.stack||error)};});")
            val deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(300)
            var lastPointer = -1
            var completed: JSONObject? = null
            val inputs = nativeInputs
            while (System.nanoTime() < deadline) {
                val observation = evaluate(webView, "return JSON.stringify({test:window.__nativePartQa,pointer:window.__nativePartPointer||null});")
                lastPartObservation = observation
                val test = observation.getJSONObject("test")
                if (test.optString("error").isNotEmpty()) throw AssertionError(test.getString("error"))
                if (!test.getBoolean("pending")) { completed = test.getJSONObject("result"); break }
                val pointer = observation.optJSONObject("pointer")
                if (pointer != null && pointer.optBoolean("pending") && pointer.getInt("id") != lastPointer) {
                    lastPointer = pointer.getInt("id")
                    inputs.put(sendPartPointer(webView, pointer))
                }
                Thread.sleep(30)
            }
            val report = completed ?: throw AssertionError("The actual native partial graft flow did not complete")
            assertEquals("PASS", report.getString("status"))
            val checks = report.getJSONObject("checks")
            assertEquals(12, checks.length())
            for (key in listOf("fullHierarchy", "multipleRoots", "exactChildExclusion", "boneSelectionUndoRedo", "trustedModelBonePick", "trustedModelFacePick", "trustedUVPaintErase", "faceSelectionUndoRedo", "sourceBoundSubmission", "actualGraftReopened", "actualGraftUndoRedo", "donorAndTargetRendered")) assertTrue(key, checks.getBoolean(key))
            assertEquals("Every actual native pointer request must be exercised once", 6, inputs.length())
            val python = EmbeddedPython.instance(context)
            val module = python.getModule("types").callAttr("ModuleType", "_viewer_part_selection_native_oracle")
            val oracle = assets.open("viewer_part_oracle.py").bufferedReader().use { it.readText() }
            python.getModule("builtins").callAttr("exec", oracle, module.get("__dict__"))
            val inspected = JSONObject(module.callAttr("inspect_json", report.toString()).toString())
            assertEquals("PASS", inspected.getString("status"))
            assertTrue(source.readBytes().contentEquals(targetBytes) && donor.readBytes().contentEquals(donorBytes))
            report.put("serialized", inspected).put("nativeInputs", inputs).put("sourcePreserved", true).put("donorPreserved", true)
            File(report.getString("outputPath")).copyTo(File(context.cacheDir, "model-viewer-part-result.unity"), overwrite = true)
            File(context.cacheDir, "model-viewer-part-selection-report.json").writeText(report.toString(2))
            instrumentation.waitForIdleSync()
            val image = instrumentation.uiAutomation.takeScreenshot() ?: throw AssertionError("The native partial graft result must produce a screenshot")
            try { File(context.cacheDir, "model-viewer-part-selection.png").outputStream().use { assertTrue(image.compress(Bitmap.CompressFormat.PNG, 100, it)) } }
            finally { image.recycle() }
            assertGameStopped()
            println("MODEL_VIEWER_PART_SELECTION_REPORT=$report")
        } catch (failure: Throwable) {
            browser?.let { preserveNativeQaFailure(context, it, "model-viewer-part-selection", failure, nativeInputs, lastPartObservation) }
            throw failure
        } finally {
            browser?.let { runCatching { run(it, "if(window.ViewerRigQa)ViewerRigQa.dispose();") } }
            instrumentation.runOnMainSync { activity?.finish() }
            source.delete(); donor.delete()
            preferences.edit().apply { if (hadGuide) putBoolean("seen_guide", seenGuide) else remove("seen_guide") }.commit()
        }
    }

    @Test
    fun existingModZIPsUseOneMultiPickerAndPreservePayloadsWhenReplacing3DThumbnails() {
        val instrumentation = InstrumentationRegistry.getInstrumentation()
        val context = instrumentation.targetContext
        val assets = instrumentation.context.assets
        val root = File(context.filesDir, "thumbnail-updater-native-${System.nanoTime()}")
        val source = File(root, "source.unity")
        val fixtures = listOf(
            Triple("viewer_thumbnail_member_6.zip", "e60eb0fa3e6e1860bb956e70337c23908faab3f2a9c66192531b645b971538f7", "member6"),
            Triple("viewer_thumbnail_member_201.zip", "473fb2c5a57c95b5259ada0c3bf88eaf7db4586f8c662d4f03cfeaceb48fa969", "member201")
        )
        val preferences = context.getSharedPreferences("elichika", Context.MODE_PRIVATE)
        val hadGuide = preferences.contains("seen_guide")
        val seenGuide = preferences.getBoolean("seen_guide", false)
        var activity: MainActivity? = null
        var browser: WebView? = null
        try {
            grantPermissions(context)
            assertGameStopped()
            root.mkdirs()
            for (name in listOf("model-viewer-thumbnail-updater-report.json", "model-viewer-thumbnail-updater.png", "model-viewer-thumbnail-updated-6.zip", "model-viewer-thumbnail-updated-201.zip")) File(context.cacheDir, name).delete()
            val neutral = assets.open("viewer_persistence.unity").use { it.readBytes() }
            assertEquals("0536f659457f2a6df0f3fb7451aa449b65720735c54e571b5204fd6d6602aee1", sha256(neutral))
            source.writeBytes(neutral)
            val paths = JSONArray()
            val pathDiagnostics = JSONArray()
            val pythonPaths = EmbeddedPython.instance(context).getModule("os.path")
            val originals = fixtures.map { (asset, expected, folder) ->
                val bytes = assets.open(asset).use { it.readBytes() }
                assertEquals(expected, sha256(bytes))
                val path = File(root, "$folder/$asset"); path.parentFile!!.mkdirs(); path.writeBytes(bytes)
                val realPath = pythonPaths.callAttr("realpath", path.absolutePath).toString()
                assertEquals("Java canonicalPath must match the actual embedded Android os.path.realpath", realPath, path.canonicalPath)
                pathDiagnostics.put(JSONObject().put("absolutePath", path.absolutePath).put("canonicalPath", path.canonicalPath).put("pythonRealPath", realPath).put("sha256", expected))
                paths.put(path.canonicalPath)
                path to bytes
            }
            File(context.cacheDir, "model-viewer-thumbnail-updater-paths.json").writeText(pathDiagnostics.toString(2))
            println("THUMBNAIL_UPDATER_ANDROID_SOURCE_PATHS=$pathDiagnostics")
            val output = File(root, "outputs"); output.mkdirs()
            preferences.edit().putBoolean("seen_guide", true).commit()
            val launched = instrumentation.startActivitySync(Intent(context, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) as MainActivity
            activity = launched
            instrumentation.runOnMainSync { NativeTabsQa.tab(launched, MainActivity.TAB_MODEL_VIEWER).select() }
            val webView = waitForWebView(launched)
            browser = webView
            waitForDom(webView, "the actual packaged existing-ZIP thumbnail tool") {
                "return JSON.stringify({ok:typeof openModelViewer==='function'&&!!window.ViewerThumbnails&&typeof ViewerThumbnails.prepareUpdater==='function'&&" +
                    "!!document.querySelector('#tool-list button[data-id=\"costume_thumbnail_replace\"]')});"
            }
            run(webView, assets.open("viewer_rig_qa.js").bufferedReader().use { it.readText() })
            run(webView, "document.getElementById('viewer-auto-face').checked=false;")
            open(webView, source.absolutePath)
            val options = JSONObject().put("paths", paths).put("outDirectory", output.absolutePath).put("expectedOwners", JSONArray().put(6).put(201))
            val helper = assets.open("viewer_thumbnail_updater_qa.js").bufferedReader().use { it.readText() }
            run(webView, helper + ";window.__nativeUpdaterQa={pending:true};NativeThumbnailUpdaterQa.run(" + options.toString() + ")" +
                ".then(function(result){window.__nativeUpdaterQa={pending:false,result:result};},function(error){window.__nativeUpdaterQa={pending:false,error:String(error.stack||error)};});")
            val report = waitForDom(webView, "one actual multi-picker and two source-bound 3D ZIP replacements", 360) {
                "var q=window.__nativeUpdaterQa;return JSON.stringify({ok:q&&!q.pending&&!q.error,error:q&&q.error||'',result:q&&q.result});"
            }.getJSONObject("result")
            assertEquals("PASS", report.getString("status"))
            val checks = report.getJSONObject("checks")
            assertEquals(10, checks.length())
            for (key in listOf("selectedFilesMode", "multipleFilesOnce", "sourcePathsPreserved", "actualToolRun", "twoAutomaticRenders", "manifestRecipients", "qualityCameraTemplate", "previewReceipts", "twoCompletedOutputs", "viewerPreserved")) assertTrue(key, checks.getBoolean(key))
            assertEquals("The actual Android checkbox picker must be exercised", "browser-checkbox-picker", report.getJSONObject("selection").getString("kind"))
            val python = EmbeddedPython.instance(context)
            val module = python.getModule("types").callAttr("ModuleType", "_viewer_thumbnail_updater_native_oracle")
            python.getModule("builtins").callAttr("exec", assets.open("viewer_thumbnail_updater_oracle.py").bufferedReader().use { it.readText() }, module.get("__dict__"))
            val sdk = python.getModule("webtools.core.viewer_thumbnails").get("_ASSETS").toString()
            val inspected = JSONObject(module.callAttr("inspect_json", report.toString(), sdk).toString())
            assertEquals("PASS", inspected.getString("status"))
            assertEquals(2, inspected.getJSONArray("outputs").length())
            for (index in originals.indices) {
                assertTrue("Every updater input ZIP must remain byte-identical", originals[index].first.readBytes().contentEquals(originals[index].second))
                val receipt = report.getJSONArray("receipts").getJSONObject(index)
                val member = receipt.getInt("character_id")
                File(receipt.getString("output_path")).copyTo(File(context.cacheDir, "model-viewer-thumbnail-updated-$member.zip"), overwrite = true)
            }
            assertTrue("The unrelated existing preview source must remain immutable", source.readBytes().contentEquals(neutral))
            report.put("serialized", inspected).put("sourcePreserved", true).put("viewerSourcePreserved", true).put("pathDiagnostics", pathDiagnostics)
            File(context.cacheDir, "model-viewer-thumbnail-updater-report.json").writeText(report.toString(2))
            instrumentation.waitForIdleSync()
            val image = instrumentation.uiAutomation.takeScreenshot() ?: throw AssertionError("The actual updater UI must produce a screenshot")
            try { File(context.cacheDir, "model-viewer-thumbnail-updater.png").outputStream().use { assertTrue(image.compress(Bitmap.CompressFormat.PNG, 100, it)) } }
            finally { image.recycle() }
            assertGameStopped()
            println("MODEL_VIEWER_THUMBNAIL_UPDATER_REPORT=$report")
        } catch (failure: Throwable) {
            browser?.let { preserveNativeQaFailure(context, it, "model-viewer-thumbnail-updater", failure, JSONArray(), null) }
            throw failure
        } finally {
            browser?.let { runCatching { run(it, "if(window.ViewerRigQa)ViewerRigQa.dispose();") } }
            instrumentation.runOnMainSync { activity?.finish() }
            root.deleteRecursively()
            preferences.edit().apply { if (hadGuide) putBoolean("seen_guide", seenGuide) else remove("seen_guide") }.commit()
        }
    }

    private fun sendPartPointer(webView: WebView, request: JSONObject): JSONObject {
        val instrumentation = InstrumentationRegistry.getInstrumentation()
        val width = request.getJSONObject("viewport").getDouble("width")
        val point = request.getJSONObject("point")
        fun geometry(): JSONObject {
            val location = IntArray(2); val inWindow = IntArray(2)
            val visible = android.graphics.Rect(); val window = android.graphics.Rect()
            var observed = JSONObject()
            instrumentation.runOnMainSync {
                webView.getLocationOnScreen(location); webView.getLocationInWindow(inWindow)
                val visibleResult = webView.getGlobalVisibleRect(visible); webView.getWindowVisibleDisplayFrame(window)
                val insets = webView.rootWindowInsets
                observed = JSONObject().put("locationX", location[0]).put("locationY", location[1]).put("windowX", inWindow[0]).put("windowY", inWindow[1])
                    .put("width", webView.width).put("height", webView.height).put("scrollX", webView.scrollX).put("scrollY", webView.scrollY)
                    .put("hasFocus", webView.hasFocus()).put("isFocused", webView.isFocused).put("windowFocus", webView.hasWindowFocus()).put("globalVisible", visibleResult)
                    .put("visible", JSONObject().put("left", visible.left).put("top", visible.top).put("right", visible.right).put("bottom", visible.bottom))
                    .put("windowVisible", JSONObject().put("left", window.left).put("top", window.top).put("right", window.right).put("bottom", window.bottom))
                    .put("insets", JSONObject().put("top", insets?.systemWindowInsetTop ?: -1).put("bottom", insets?.systemWindowInsetBottom ?: -1))
            }
            return observed
        }
        val beforeFocus = geometry()
        val location = intArrayOf(beforeFocus.getInt("locationX"), beforeFocus.getInt("locationY"))
        val nativeWidth = beforeFocus.getInt("width")
        // The helper has already exposed and measured the actual donor canvas.
        // Changing focus here can scroll it away before the native event arrives.
        instrumentation.waitForIdleSync()
        val afterFocus = geometry()
        assertTrue(width > 0 && nativeWidth > 0)
        val scale = nativeWidth / width
        val x = (location[0] + point.getDouble("x") * scale).toFloat()
        val y = (location[1] + point.getDouble("y") * scale).toFloat()
        val dom = evaluate(webView, "var p=" + point.toString() + ",expected=" + request.getJSONObject("rect").toString() + ",v=window.visualViewport,t=document.elementFromPoint(p.x,p.y),r=t&&t.getBoundingClientRect();" +
            "return JSON.stringify({innerWidth:innerWidth,innerHeight:innerHeight,dpr:devicePixelRatio,visualViewport:v?{width:v.width,height:v.height,offsetLeft:v.offsetLeft,offsetTop:v.offsetTop,scale:v.scale}:null," +
            "actualDonorCanvas:!!(t&&t.tagName==='CANVAS'&&t.closest('#viewer-part-transplant'))," +
            "sameMeasuredRect:!!r&&['left','top','width','height'].every(function(k){return Math.abs(r[k]-expected[k])<=1;})," +
            "target:t?{tag:t.tagName,id:t.id,className:typeof t.className==='string'?t.className:'',rect:{left:r.left,top:r.top,width:r.width,height:r.height}}:null," +
            "active:document.activeElement?{tag:document.activeElement.tagName,id:document.activeElement.id}:null});")
        val diagnostic = JSONObject().put("id", request.getInt("id")).put("target", request.getString("target")).put("css", point)
            .put("viewportWidth", width).put("webViewWidth", nativeWidth).put("scale", scale).put("screenX", x.toDouble()).put("screenY", y.toDouble())
            .put("beforeFocus", beforeFocus).put("afterFocus", afterFocus).put("domBeforeSend", dom)
            .put("toolType", MotionEvent.TOOL_TYPE_FINGER)
            .put("source", "Instrumentation.sendPointerSync/SOURCE_TOUCHSCREEN")
        val cache = InstrumentationRegistry.getInstrumentation().targetContext.cacheDir
        File(cache, "model-viewer-part-last-input.json").writeText(diagnostic.toString(2))
        println("MODEL_VIEWER_PART_NATIVE_INPUT=$diagnostic")
        assertTrue("Native donor input must still hit the exact measured donor canvas: $diagnostic", dom.getBoolean("actualDonorCanvas") && dom.getBoolean("sameMeasuredRect"))
        val visible = afterFocus.getJSONObject("visible"); val window = afterFocus.getJSONObject("windowVisible")
        assertTrue("The real native point must be inside the visible WebView before injection: $diagnostic", afterFocus.getBoolean("globalVisible") &&
            x >= visible.getInt("left") && x < visible.getInt("right") && y >= visible.getInt("top") && y < visible.getInt("bottom") &&
            x >= window.getInt("left") && x < window.getInt("right") && y >= window.getInt("top") && y < window.getInt("bottom"))
        val downTime = SystemClock.uptimeMillis()
        val properties = MotionEvent.PointerProperties().apply { id = 0; toolType = MotionEvent.TOOL_TYPE_FINGER }
        val coordinates = MotionEvent.PointerCoords().apply { this.x = x; this.y = y; pressure = 1f; size = 1f }
        val down = MotionEvent.obtain(downTime, downTime, MotionEvent.ACTION_DOWN, 1, arrayOf(properties), arrayOf(coordinates), 0, 0, 1f, 1f, 0, 0, InputDevice.SOURCE_TOUCHSCREEN, 0)
        coordinates.pressure = 0f
        val up = MotionEvent.obtain(downTime, downTime + 60, MotionEvent.ACTION_UP, 1, arrayOf(properties), arrayOf(coordinates), 0, 0, 1f, 1f, 0, 0, InputDevice.SOURCE_TOUCHSCREEN, 0)
        try {
            down.source = InputDevice.SOURCE_TOUCHSCREEN; up.source = InputDevice.SOURCE_TOUCHSCREEN
            instrumentation.sendPointerSync(down); SystemClock.sleep(60); instrumentation.sendPointerSync(up)
        } finally { down.recycle(); up.recycle() }
        instrumentation.waitForIdleSync()
        return diagnostic
    }

    private fun preserveNativeQaFailure(context: Context, webView: WebView, prefix: String, failure: Throwable, inputs: JSONArray, observation: JSONObject?) {
        val report = JSONObject().put("status", "FAIL").put("error", failure.toString()).put("stack", failure.stackTraceToString())
            .put("nativeInputs", inputs).put("lastObservation", observation ?: JSONObject.NULL)
        runCatching { report.put("browser", evaluate(webView, "return JSON.stringify({part:window.__nativePartDiagnostic||null,pointer:window.__nativePartPointer||null,state:window.ModelViewer?ModelViewer.getState():null,picker:{crumb:document.getElementById('picker-crumb').textContent,entries:Array.from(document.querySelectorAll('#picker-entries input[data-path]')).map(function(e){return {path:e.dataset.path,checked:e.checked};})}});")) }
            .onFailure { report.put("diagnosticError", it.toString()) }
        File(context.cacheDir, "$prefix-report.json").writeText(report.toString(2))
        runCatching {
            val image = InstrumentationRegistry.getInstrumentation().uiAutomation.takeScreenshot() ?: return@runCatching
            try { File(context.cacheDir, "$prefix.png").outputStream().use { image.compress(Bitmap.CompressFormat.PNG, 100, it) } } finally { image.recycle() }
        }
        println("NATIVE_NEW_FEATURE_FAILURE=$report")
    }

    private fun exerciseNativeAssetNavigation(activity: MainActivity, webView: WebView, authoring: JSONObject): JSONObject {
        val instrumentation = InstrumentationRegistry.getInstrumentation()
        val before = evaluate(webView, "window.__nativeNavigationMarker='retained-document-'+Date.now();" +
            "var s=ModelViewer.getState();return JSON.stringify({id:s.modelId,camera:s.camera,marker:window.__nativeNavigationMarker});")
        fun select(id: String) {
            instrumentation.runOnMainSync {
                NativeTabsQa.tab(activity, id).select()
                val visible = descendants(activity.findViewById(R.id.content)).filterIsInstance<WebView>().filter { it.visibility == View.VISIBLE }
                assertEquals("All native asset tabs must reveal exactly the same WebView", listOf(webView), visible.toList())
                assertEquals(id, NativeTabsQa.selectedId(activity))
                val toolViews = descendants(activity.findViewById(R.id.content)).filterIsInstance<WebView>().filter {
                    android.net.Uri.parse(it.url ?: "").port == 8770
                }.toList()
                assertEquals("Never create a second webtools document for another editor tab", listOf(webView), toolViews)
            }
        }
        fun waitSection(section: String) = waitForDom(webView, "native-selected $section section") {
            "return JSON.stringify({ok:window.ElichikaNavigation&&ElichikaNavigation.currentSection()===" + JSONObject.quote(section) +
                "&&document.getElementById('tab-" + section + "').classList.contains('active')});"
        }
        select(MainActivity.TAB_ASSET_TOOLS)
        waitSection("tools")
        run(webView, "document.querySelector('#tool-list button[data-id=\"mesh_baker\"]').click();" +
            "var input=document.querySelector('#tool-form [data-name=\"in_path\"]');if(!input)throw new Error('The real Mesh Baker form is required');" +
            "input.value='native-navigation-unsaved-draft.unity';input.dispatchEvent(new Event('input',{bubbles:true}));")
        select(MainActivity.TAB_MV_STUDIO)
        waitSection("mv")
        waitForDom(webView, "the shared MV timeline") {
            "return JSON.stringify({ok:!!window.MVStudio&&MVStudio.getState().visible&&!!document.getElementById('mv-timeline-grid')});"
        }
        select(MainActivity.TAB_MODEL_VIEWER)
        waitSection("viewer")
        val after = evaluate(webView, "var s=ModelViewer.getState();return JSON.stringify({id:s.modelId,camera:s.camera,marker:window.__nativeNavigationMarker,authoring:ModelViewer.getAuthoringState()});")
        assertEquals("Switching outer destinations must preserve the live document", before.getString("marker"), after.getString("marker"))
        assertEquals("Switching native tabs must not prepare another model", before.getString("id"), after.getString("id"))
        assertEquals("Pending Node and Mesh edits must survive native navigation", authoring.getJSONArray("edits").toString(), after.getJSONObject("authoring").getJSONArray("edits").toString())
        for (key in listOf("position", "target")) {
            val original = before.getJSONObject("camera").getJSONArray(key)
            val current = after.getJSONObject("camera").getJSONArray(key)
            for (axis in 0..2) assertEquals("Keep the actual viewer camera $key/$axis", original.getDouble(axis), current.getDouble(axis), 1e-5)
        }
        assertEquals(before.getJSONObject("camera").getDouble("fov"), after.getJSONObject("camera").getDouble("fov"), 1e-5)
        instrumentation.runOnMainSync {
            NativeTabsQa.tab(activity, MainActivity.TAB_ASSET_TOOLS).select()
            NativeTabsQa.tab(activity, MainActivity.TAB_MODEL_VIEWER).select()
            NativeTabsQa.tab(activity, MainActivity.TAB_ASSET_TOOLS).select()
        }
        waitSection("tools")
        instrumentation.runOnMainSync { assertEquals(MainActivity.TAB_ASSET_TOOLS, NativeTabsQa.selectedId(activity)) }
        val draft = evaluate(webView, "return JSON.stringify({draft:document.querySelector('#tool-form [data-name=\"in_path\"]').value});")
        assertEquals("Tools keep their unsaved form while the model is open", "native-navigation-unsaved-draft.unity", draft.getString("draft"))
        run(webView, "ElichikaNavigation.showSection('viewer');")
        waitSection("viewer")
        val until = System.nanoTime() + TimeUnit.SECONDS.toNanos(10)
        var selected: String? = null
        while (System.nanoTime() < until) {
            instrumentation.runOnMainSync { selected = NativeTabsQa.selectedId(activity) }
            if (selected == MainActivity.TAB_MODEL_VIEWER) break
            Thread.sleep(25)
        }
        assertEquals("Page actions must select the separate native model viewer tab", MainActivity.TAB_MODEL_VIEWER, selected)
        assertEquals("Page-directed navigation must keep the same unsaved edits", authoring.getJSONArray("edits").toString(),
            evaluate(webView, "return JSON.stringify(ModelViewer.getAuthoringState());").getJSONArray("edits").toString())
        run(webView, """
            window.__assetNavigationFrameResult=null;
            var frame=document.createElement('iframe');
            frame.id='native-navigation-frame-probe';frame.style.display='none';
            frame.srcdoc="<script>var bridge=window.ElichikaNavigationNative;if(bridge)bridge.postMessage(JSON.stringify({event:'change',section:'tools'}));parent.__assetNavigationFrameResult={ready:true,bridge:!!bridge};</script>";
            document.body.appendChild(frame);
        """.trimIndent())
        val frameProbe = waitForDom(webView, "the child-frame navigation guard") {
            "var value=window.__assetNavigationFrameResult;return JSON.stringify({ok:!!value&&value.ready,bridge:value?value.bridge:null});"
        }
        instrumentation.waitForIdleSync()
        instrumentation.runOnMainSync { assertEquals("A child frame must not control native top-level navigation", MainActivity.TAB_MODEL_VIEWER, NativeTabsQa.selectedId(activity)) }
        run(webView, "document.getElementById('native-navigation-frame-probe').remove();" +
            "ElichikaNavigationNative.postMessage('not-json');ElichikaNavigationNative.postMessage(JSON.stringify({event:'change',section:'gallery'}));")
        instrumentation.waitForIdleSync()
        instrumentation.runOnMainSync { assertEquals("Malformed or unsupported navigation messages must be ignored", MainActivity.TAB_MODEL_VIEWER, NativeTabsQa.selectedId(activity)) }
        val embedded = evaluate(webView, "var header=document.querySelector('header');return JSON.stringify({embedded:new URLSearchParams(location.search).get('embedded')," +
            "language:new URLSearchParams(location.search).get('lang'),hiddenHeader:!header||getComputedStyle(header).display==='none'});")
        assertEquals("1", embedded.getString("embedded"))
        assertTrue("The native shell must remove the duplicate inner header", embedded.getBoolean("hiddenHeader"))
        assertEquals(Lang.effective(activity), embedded.getString("language"))
        return JSONObject().put("sharedWebView", true).put("liveDocumentRetained", true).put("modelAndCameraRetained", true)
            .put("unsavedNodeAndMeshRetained", true).put("toolsDraftRetained", true)
            .put("rapidNativeSelection", true).put("mvSharedWebView", true)
            .put("pageToNativeSynchronized", true).put("childFrameProbe", frameProbe)
            .put("unsupportedMessagesIgnored", true).put("embedded", embedded)
    }

    private fun exerciseAccessoryUnclip(context: Context, webView: WebView): JSONObject {
        assertGameStopped()
        val bytes = InstrumentationRegistry.getInstrumentation().context.assets.open("viewer_accessory_overlap.unity").use { it.readBytes() }
        assertEquals("Use the audited own-geometry accessory fixture", "4d59e904442cd75bb70368e16a46c369ad977a3b73677cff581a6fc53d8e043e", sha256(bytes))
        val source = File(context.filesDir, "viewer-accessory-native-${System.nanoTime()}.unity")
        source.writeBytes(bytes)
        try {
            val python = EmbeddedPython.instance(context)
            val packagedModule = python.getModule("webtools.core.model_accessory_unclip")
            assertEquals("webtools.core.model_accessory_unclip", packagedModule.get("__name__").toString())
            val previous = evaluate(webView, "return JSON.stringify({id:ModelViewer.getState().modelId||''});").getString("id")
            run(webView, "if(document.getElementById('viewer-auto-face').checked)document.getElementById('viewer-auto-face').click();openModelViewer([" + JSONObject.quote(source.absolutePath) + "]);")
            waitForNewModel(webView, previous, JSONArray().put(source.absolutePath))
            waitForDom(webView, "the actual packaged accessory script, serialized skin and editing session") {
                "var s=ModelViewer.getState(),m=ModelViewer.getEditingMetadata(),p=s.loaded?ModelViewer.renderProbe(33):{ready:false};" +
                    "return JSON.stringify({ok:!!window.ViewerAccessories&&s.loaded&&!s.loading&&!s.contextLost&&s.stats.meshes===1&&s.stats.vertices===21&&" +
                    "!!s.rig&&s.rig.available&&!!m&&m.available&&!!m.token&&p.ready&&p.glError===0&&!!s.accessories," +
                    "error:s.error||(document.readyState==='complete'&&!window.ViewerAccessories?'Missing packaged accessory script':''),state:s});"
            }
            assertBoneScale(webView, "BreastSize", doubleArrayOf(1.5, 1.5, 1.5))
            run(webView, "document.getElementById('viewer-body-adjustments').open=true;document.getElementById('viewer-node-editor').open=true;")
            clickVisible(webView, "viewer-editor-node-tab")
            for (axis in listOf("X", "Y", "Z")) boneInput(webView, "BreastSize", "scale", axis, 2.0)
            input(webView, "viewer-save-method", "node")
            val body = evaluate(webView, "return JSON.stringify(ModelViewer.getAuthoringState());")
            assertEquals(1, body.getJSONArray("edits").length())
            assertEquals("node", body.getJSONArray("edits").getJSONObject(0).getString("method"))
            assertFalse(body.getJSONArray("edits").getJSONObject(0).getBoolean("compensate"))
            run(webView, "document.getElementById('viewer-accessory-card').open=true;var checkbox=document.getElementById('viewer-accessory-enabled');" +
                "if(checkbox.disabled)throw new Error('The real source-bound accessory checkbox must be enabled');if(!checkbox.checked)checkbox.click();")
            val ready = waitForDom(webView, "the actual accessory HTTP request and derived preview") {
                "var s=ModelViewer.getState(),a=s.accessories;return JSON.stringify({ok:a&&a.enabled&&!a.pending&&!a.error&&a.status==='ready'&&a.changed>0," +
                    "error:a&&a.error||'',accessories:a,authoring:ModelViewer.getAuthoringState()});"
            }
            assertEquals(1, ready.getJSONObject("accessories").getInt("changed"))
            val authored = ready.getJSONObject("authoring")
            assertEquals("Derived anchor movement must never become a second body edit", 1, authored.getJSONArray("edits").length())
            assertEquals(1.0, authored.getJSONObject("accessoryUnclip").getDouble("strength"), 1e-9)
            assertEquals(.15, authored.getJSONObject("accessoryUnclip").getDouble("overlap"), 1e-9)
            assertFalse(authored.getJSONObject("accessoryUnclip").getBoolean("closeGaps"))
            run(webView, "window.__nativeAccessoryResponse={done:false};var a=ModelViewer.getAuthoringState();delete a.unsupported;" +
                "fetch('/api/viewer/edit/accessories',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({token:ModelViewer.getEditingMetadata().token,state:a})})" +
                ".then(function(r){return r.json().then(function(v){if(!r.ok||v.error)throw new Error(v.error||'Accessory endpoint failed');return v;});})" +
                ".then(function(v){window.__nativeAccessoryResponse={done:true,value:v};},function(e){window.__nativeAccessoryResponse={done:true,error:String(e)};});")
            val response = waitForDom(webView, "the independent actual accessory endpoint response") {
                "var r=window.__nativeAccessoryResponse;return JSON.stringify({ok:r.done&&!r.error,error:r.error||'',value:r.value});"
            }.getJSONObject("value")
            assertEquals("applied", response.getJSONObject("summary").getString("status"))
            assertEquals(1, response.getJSONObject("summary").getInt("changed"))
            val delta = response.getJSONArray("corrections").getJSONObject(0).getJSONArray("delta")
            // Independent original fixture centroid in Spine2. No production
            // planning/CLI function computes this oracle: (uniform2 - 1)*C.
            val expectedDelta = doubleArrayOf(-.25166666666666665, .013333333333333334, .025)
            for (axis in 0..2) assertEquals("Three-space accessory delta axis$axis", expectedDelta[axis], delta.getDouble(axis), 2e-6)
            val anchorIdentity = evaluate(webView, "var m=ModelViewer.getEditingMetadata(),s=ModelViewer.getState();" +
                "var nodes=m.nodes.filter(function(n){return n.name==='PartsA_Offset';});" +
                "if(nodes.length!==1)throw new Error('The accessory fixture must have one metadata anchor');" +
                "var bones=s.rig.bones.filter(function(b){return String(b.node)===String(nodes[0].node);});" +
                "if(bones.length!==1)throw new Error('The metadata node must identify one actual rig anchor');" +
                "return JSON.stringify({node:String(nodes[0].node),publicName:bones[0].name,position:bones[0].position});")
            assertEquals("The preview and endpoint must identify the same unique anchor", response.getJSONArray("corrections").getJSONObject(0).get("node").toString(), anchorIdentity.getString("node"))
            val anchor = anchorIdentity.getJSONArray("position")
            val expectedThreePosition = doubleArrayOf(-.26166666666666666, .03333333333333333, .045)
            for (axis in 0..2) assertEquals("The real preview must install the endpoint correction axis$axis", expectedThreePosition[axis], anchor.getDouble(axis), 2e-6)
            val saved = save(webView)
            checkOutputs(saved, source)
            val recipe = JSONObject(File(saved.getString("recipePath")).readText())
            assertTrue(recipe.getJSONObject("state").has("accessoryUnclip"))
            assertEquals(1, recipe.getJSONObject("state").getJSONArray("edits").length())
            val inspect = python.getModule("types").callAttr("ModuleType", "_native_accessory_serialized_oracle")
            python.getModule("builtins").callAttr("exec", accessoryInspectionScript, inspect.get("__dict__"))
            val inspected = JSONObject(inspect.callAttr("inspect_json", source.absolutePath,
                saved.getJSONArray("previewPaths").getString(0)).toString())
            assertEquals(1, inspected.getInt("changedAnchors"))
            assertTrue(inspected.getBoolean("allMeshesAndTexturesByteIdentical"))
            assertTrue(inspected.getBoolean("otherRawObjectsByteIdentical"))
            assertTrue(source.readBytes().contentEquals(bytes))
            assertGameStopped()
            return JSONObject().put("status", "PASS").put("fixtureSha256", sha256(bytes))
                .put("packagedModule", packagedModule.get("__name__").toString())
                .put("actualHttpResponse", response).put("actualPreview", ready.getJSONObject("accessories"))
                .put("actualAnchorIdentity", anchorIdentity)
                .put("actualSerializedOracle", inspected).put("sourcePreserved", true)
                .put("derivedOffsetExcludedFromEdits", true).put("recipeFlagPreserved", true)
        } finally { source.delete() }
    }

    private fun exerciseTransplantPicker(activity: MainActivity, webView: WebView): JSONObject {
        val instrumentation = InstrumentationRegistry.getInstrumentation()
        assertGameStopped()
        // Make a fresh unsaved edit after the preceding serialized uniform2
        // check. The popup must leave this live authoring session untouched.
        boneInput(webView, "BreastSize", "scale", "X", 1.9)
        waitForDom(webView, "the pending Node+Accessory session before tool selection") {
            "var s=ModelViewer.getState(),a=ModelViewer.getAuthoringState(),c=s.accessories;return JSON.stringify({" +
                "ok:!!a.accessoryUnclip&&a.edits.length===1&&c&&c.status==='ready'&&!c.pending&&!c.error,error:c&&c.error||''});"
        }
        run(webView, "var s=ModelViewer.getState();window.__nativeTransplantReference={model:s.modelId,camera:JSON.parse(JSON.stringify(s.camera))," +
            "token:ModelViewer.getEditingMetadata().token,authoring:JSON.stringify(ModelViewer.getAuthoringState())};" +
            "if(performance.setResourceTimingBufferSize)performance.setResourceTimingBufferSize(2048);")
        instrumentation.runOnMainSync { NativeTabsQa.tab(activity, MainActivity.TAB_ASSET_TOOLS).select() }
        waitForDom(webView, "the native Asset tools destination") {
            "return JSON.stringify({ok:ElichikaNavigation.currentSection()==='tools'&&document.getElementById('tab-tools').classList.contains('active')});"
        }
        run(webView, "var tool=document.querySelector('#tool-list button[data-id=\"costume_transplant\"]');" +
            "if(!tool)throw new Error('The packaged Costume Transplant tool is missing');tool.click();" +
            "function field(name){return document.querySelector('#tool-form [data-name=\"'+name+'\"]');}" +
            "field('donor').value='/native/manual-donor.unity';field('target').value='/native/manual-target.unity';" +
            "field('suffix').value='_native_cancel_draft';field('preserve_physics').checked=false;field('mask_handling').checked=false;")
        fun snapshot(): JSONObject = evaluate(webView, "function field(name){return document.querySelector('#tool-form [data-name=\"'+name+'\"]');}" +
            "var s=ModelViewer.getState(),r=window.__nativeTransplantReference,delta=0;['position','target'].forEach(function(key){" +
            "s.camera[key].forEach(function(v,i){delta=Math.max(delta,Math.abs(v-r.camera[key][i]));});});delta=Math.max(delta,Math.abs(s.camera.fov-r.camera.fov));" +
            "return JSON.stringify({modelSame:s.modelId===r.model,tokenSame:ModelViewer.getEditingMetadata().token===r.token,cameraDelta:delta," +
            "authoringSame:JSON.stringify(ModelViewer.getAuthoringState())===r.authoring,section:ElichikaNavigation.currentSection()," +
            "donor:field('donor').value,target:field('target').value,suffix:field('suffix').value,preservePhysics:field('preserve_physics').checked," +
            "maskHandling:field('mask_handling').checked,importRequests:performance.getEntriesByType('resource').filter(function(e){return new URL(e.name).pathname==='/api/viewer/game/import';}).length});")
        val before = snapshot()
        val dialogs = JSONArray()
        for (fieldName in listOf("donor", "target")) {
            run(webView, "var button=document.querySelector('[data-game-asset-field=\"$fieldName\"]');" +
                "if(!button)throw new Error('The dedicated $fieldName game-assets button is missing');button.scrollIntoView({block:'center'});")
            waitForDom(webView, "the visible $fieldName game-assets button") {
                "var b=document.querySelector('[data-game-asset-field=\"$fieldName\"]'),r=b.getBoundingClientRect(),hit=document.elementFromPoint(r.left+r.width/2,r.top+r.height/2);" +
                    "return JSON.stringify({ok:!b.disabled&&r.width>=44&&r.height>=44&&r.left>=0&&r.right<=innerWidth+1&&r.top>=0&&r.bottom<=innerHeight+1&&(hit===b||b.contains(hit))});"
            }
            val trigger = evaluate(webView, "var b=document.querySelector('[data-game-asset-field=\"$fieldName\"]');" +
                "var label=b.getAttribute('title').split(' · ').pop();b.click();return JSON.stringify({label:label});")
            waitForDom(webView, "the $fieldName popup and real stock character catalog") {
                "var d=document.getElementById('viewer-game-assets-dialog'),c=document.getElementById('viewer-game-character'),p=document.getElementById('viewer-game-platform');" +
                    "return JSON.stringify({ok:d.open&&p&&p.type==='checkbox'&&Array.prototype.some.call(c.options,function(o){return !!o.value;})," +
                    "error:document.getElementById('viewer-game-assets-status').classList.contains('viewer-warning')?document.getElementById('viewer-game-assets-status').textContent:''});"
            }
            run(webView, "var c=document.getElementById('viewer-game-character');c.value=Array.prototype.filter.call(c.options,function(o){return !!o.value;})[0].value;c.dispatchEvent(new Event('change',{bubbles:true}));")
            val catalog = waitForDom(webView, "the $fieldName popup's actual nonempty costume catalog") {
                "var d=document.getElementById('viewer-game-assets-dialog'),c=document.getElementById('viewer-game-costume'),p=document.getElementById('viewer-game-platform'),r=d.getBoundingClientRect();" +
                    "var choices=Array.prototype.filter.call(c.options,function(o){return !!o.value;});return JSON.stringify({ok:d.open&&choices.length>0&&!document.getElementById('viewer-game-import').disabled," +
                    "title:document.getElementById('viewer-game-assets-title').textContent,alternatePlatform:p.value,alternateChecked:p.checked," +
                    "characters:document.getElementById('viewer-game-character').options.length-1,costumes:choices.length,dialogWidth:r.width,dialogHeight:r.height," +
                    "error:document.getElementById('viewer-game-assets-status').classList.contains('viewer-warning')?document.getElementById('viewer-game-assets-status').textContent:''});"
            }
            assertTrue("The popup must identify its requested model field", catalog.getString("title").endsWith(trigger.getString("label")))
            assertFalse("Cancel must not retain the unsubmitted iOS opt-in from the other field", catalog.getBoolean("alternateChecked"))
            assertEquals("Android's alternate bundle choice must be iOS", "ios", catalog.getString("alternatePlatform"))
            assertTrue(catalog.getInt("characters") > 0 && catalog.getInt("costumes") > 0)
            assertTrue("The shared modal must be visible outside the hidden 3D section", catalog.getDouble("dialogWidth") > 200 && catalog.getDouble("dialogHeight") > 200)
            run(webView, "window.__nativeTransplantPaintFrames=0;requestAnimationFrame(function(){window.__nativeTransplantPaintFrames=1;" +
                "requestAnimationFrame(function(){window.__nativeTransplantPaintFrames=2;});});")
            val platformHit = waitForDom(webView, "the painted and directly usable $fieldName platform control", 30) {
                "var d=document.getElementById('viewer-game-assets-dialog'),p=document.getElementById('viewer-game-platform'),r=p.getBoundingClientRect()," +
                    "hit=document.elementFromPoint(r.left+r.width/2,r.top+r.height/2),style=getComputedStyle(d);" +
                    "return JSON.stringify({ok:window.__nativeTransplantPaintFrames===2&&d.open&&style.display!=='none'&&style.visibility!=='hidden'&&" +
                    "!p.disabled&&r.width>0&&r.height>0&&r.left>=0&&r.top>=0&&r.right<=innerWidth+1&&r.bottom<=innerHeight+1&&" +
                    "!!hit&&d.contains(hit)&&(hit===p||p.contains(hit)),frames:window.__nativeTransplantPaintFrames,dialogOpen:d.open," +
                    "alternatePlatform:p.value,alternateChecked:p.checked,hitTag:hit&&hit.tagName,hitId:hit&&hit.id,hitInsideDialog:!!hit&&d.contains(hit)," +
                    "left:r.left,top:r.top,width:r.width,height:r.height});"
            }
            catalog.put("nativePlatformHit", platformHit)
            if (fieldName == "donor") {
                waitForWebViewVisualState(webView)
                catalog.put("nativeVisualStateDrawn", true)
                val image = instrumentation.uiAutomation.takeScreenshot()
                    ?: throw AssertionError("The acknowledged native modal must produce a screenshot")
                try {
                    File(activity.cacheDir, "costume-transplant-picker.png").outputStream().use {
                        assertTrue(image.compress(Bitmap.CompressFormat.PNG, 100, it))
                    }
                } finally { image.recycle() }
                run(webView, "document.getElementById('viewer-game-platform').click();")
                waitForDom(webView, "the unsubmitted iOS opt-in before donor cancel") {
                    "var p=document.getElementById('viewer-game-platform');return JSON.stringify({ok:p.checked&&p.value==='ios'});"
                }
            }
            run(webView, if (fieldName == "donor") "document.querySelector('#viewer-game-assets-dialog .modal-head button').click();"
                else "document.querySelector('#viewer-game-assets-dialog .viewer-game-assets-actions button:not(#viewer-game-import)').click();")
            waitForDom(webView, "the canceled $fieldName popup") {
                "return JSON.stringify({ok:!document.getElementById('viewer-game-assets-dialog').open});"
            }
            val after = snapshot()
            for (key in listOf("donor", "target", "suffix", "preservePhysics", "maskHandling")) {
                assertEquals("Cancel must preserve the existing $key value", before.get(key), after.get(key))
            }
            assertTrue(after.getBoolean("modelSame") && after.getBoolean("tokenSame") && after.getBoolean("authoringSame"))
            assertEquals("The picker must not move the existing preview camera", 0.0, after.getDouble("cameraDelta"), 1e-7)
            assertEquals("tools", after.getString("section"))
            assertEquals("No body import/download may run during this native cancel-only smoke", before.getInt("importRequests"), after.getInt("importRequests"))
            instrumentation.runOnMainSync {
                assertEquals(MainActivity.TAB_ASSET_TOOLS, NativeTabsQa.selectedId(activity))
                val visible = descendants(activity.findViewById(R.id.content)).filterIsInstance<WebView>().filter { it.visibility == View.VISIBLE }.toList()
                assertEquals("The modal must keep the same active shared WebView", listOf(webView), visible)
            }
            dialogs.put(JSONObject().put("field", fieldName).put("catalog", catalog).put("cancelPreservedDraftsAndScene", true))
        }
        assertFalse("Donor and target titles must distinguish their destinations", dialogs.getJSONObject(0).getJSONObject("catalog").getString("title") == dialogs.getJSONObject(1).getJSONObject("catalog").getString("title"))
        run(webView, "document.querySelector('#tool-list button[data-id=\"iosapk_import\"]').click();" +
            "var mode=document.getElementById('f_base_mode');mode.value='manual';mode.dispatchEvent(new Event('change',{bubbles:true}));")
        val lockedPlatforms = JSONArray()
        for ((direction, platformName) in listOf("android_to_ios" to "iOS", "ios_to_android" to "Android")) {
            run(webView, "var direction=document.getElementById('f_direction');direction.value='$direction';" +
                "direction.dispatchEvent(new Event('change',{bubbles:true}));" +
                "var trigger=document.querySelector('[data-game-asset-field=\"target\"]');trigger.scrollIntoView({block:'center'});trigger.click();")
            lockedPlatforms.put(waitForDom(webView, "the locked $platformName original in the conversion picker") {
                "var d=document.getElementById('viewer-game-assets-dialog'),p=d.querySelector('.viewer-game-assets-platform')," +
                    "c=d.querySelector('#viewer-game-character'),alt=d.querySelector('#viewer-game-platform'),dl=d.querySelector('#viewer-game-download');" +
                    "return JSON.stringify({ok:d.open&&p&&p.tagName==='SPAN'&&p.textContent.endsWith(' · $platformName')&&" +
                    "p.getBoundingClientRect().height>0&&!alt&&dl&&!dl.checked&&c&&c.options.length>1," +
                    "platform:p&&p.textContent,hasAlternate:!!alt,downloadOptIn:!!(dl&&dl.checked)});"
            })
            run(webView, "document.querySelector('#viewer-game-assets-dialog .modal-head button').click();")
            waitForDom(webView, "the closed $platformName conversion picker") {
                "return JSON.stringify({ok:!document.getElementById('viewer-game-assets-dialog').open});"
            }
        }
        val afterConverter = evaluate(webView, "var s=ModelViewer.getState(),r=window.__nativeTransplantReference;" +
            "return JSON.stringify({modelSame:s.modelId===r.model,tokenSame:ModelViewer.getEditingMetadata().token===r.token," +
            "authoringSame:JSON.stringify(ModelViewer.getAuthoringState())===r.authoring," +
            "importRequests:performance.getEntriesByType('resource').filter(function(e){return new URL(e.name).pathname==='/api/viewer/game/import';}).length});")
        assertTrue(afterConverter.getBoolean("modelSame") && afterConverter.getBoolean("tokenSame") && afterConverter.getBoolean("authoringSame"))
        assertEquals("Opening a direction-locked picker must not import a body", before.getInt("importRequests"), afterConverter.getInt("importRequests"))
        assertGameStopped()
        waitForWebViewVisualState(webView)
        return JSONObject().put("status", "PASS").put("scope", "Actual native buttons and local stock catalog; cancel only, no body download or transplant execution")
            .put("dialogs", dialogs).put("lockedConverterPlatforms", lockedPlatforms).put("sameWebView", true).put("pendingNodeAndAccessoryPreserved", true)
            .put("modelTokenAndCameraPreserved", true).put("manualDraftsAndOptionsPreserved", true)
            .put("nativeToolsSelectionPreserved", true).put("unsubmittedPlatformNotRetained", true).put("bodyImportRequests", 0)
    }

    private fun waitForWebViewVisualState(webView: WebView) {
        val instrumentation = InstrumentationRegistry.getInstrumentation()
        val drawn = CountDownLatch(1)
        val request = System.nanoTime()
        instrumentation.runOnMainSync {
            webView.postVisualStateCallback(request, object : WebView.VisualStateCallback() {
                override fun onComplete(requestId: Long) {
                    assertEquals(request, requestId)
                    val observer = webView.viewTreeObserver
                    val listener = object : android.view.ViewTreeObserver.OnDrawListener {
                        override fun onDraw() {
                            webView.post {
                                if (observer.isAlive) observer.removeOnDrawListener(this)
                                drawn.countDown()
                            }
                        }
                    }
                    observer.addOnDrawListener(listener)
                    webView.invalidate()
                }
            })
        }
        assertTrue("The actual WebView must draw its acknowledged modal state", drawn.await(15, TimeUnit.SECONDS))
        instrumentation.waitForIdleSync()
    }

    private val accessoryInspectionScript = """
        import copy, hashlib, json, math
        from pathlib import Path
        import UnityPy

        def inspect_json(original_path, output_path):
            source = Path(original_path).read_bytes()
            assert hashlib.sha256(source).hexdigest() == '4d59e904442cd75bb70368e16a46c369ad977a3b73677cff581a6fc53d8e043e'
            def records(raw):
                env = UnityPy.load(raw)
                objects = {obj.path_id: obj for obj in env.objects}
                assert len(objects) == len(env.objects)
                names = {obj.path_id: obj.read_typetree()['m_Name'] for obj in env.objects if obj.type.name == 'GameObject'}
                transforms = {names[obj.read_typetree()['m_GameObject']['m_PathID']]: obj for obj in env.objects if obj.type.name == 'Transform'}
                return objects, transforms
            before, old_transforms = records(source)
            after, new_transforms = records(Path(output_path).read_bytes())
            assert before.keys() == after.keys()
            anchor = old_transforms['PartsA_Offset'].path_id
            body = old_transforms['BreastSize'].path_id
            old_position = old_transforms['PartsA_Offset'].read_typetree()['m_LocalPosition']
            actual = new_transforms['PartsA_Offset'].read_typetree()['m_LocalPosition']
            # Independent fixture constants: centroid C under the identity
            # Spine2 rotation/scale; requested uniform2 gives local delta C.
            expected = (.01 + .25166666666666665, .02 + .013333333333333334, .02 + .025)
            for axis, value in zip('xyz', expected):
                assert math.isclose(actual[axis], value, abs_tol=2e-6), (axis, actual[axis], value)
                assert math.isclose(old_position[axis], {'x':.01,'y':.02,'z':.02}[axis], abs_tol=2e-7)
            components = [key for key, obj in before.items() if obj.type.name == 'MonoBehaviour' and 'scaleValues' in obj.read_typetree()]
            assert len(components) == 1
            component = components[0]
            old_settings = before[component].read_typetree()
            new_settings = after[component].read_typetree()
            assert len(old_settings['scaleValues']) == len(new_settings['scaleValues']) == 1
            old_record, new_record = old_settings['scaleValues'][0], new_settings['scaleValues'][0]
            assert old_record['target']['m_PathID'] == new_record['target']['m_PathID'] == body
            assert all(math.isclose(old_record['scaledValue'][axis], 1.5, abs_tol=1e-7) for axis in 'xyz')
            assert all(math.isclose(new_record['scaledValue'][axis], 2., abs_tol=1e-7) for axis in 'xyz')
            expected_settings = copy.deepcopy(old_settings)
            expected_settings['scaleValues'][0]['scaledValue'] = dict.fromkeys('xyz', 2.)
            assert new_settings == expected_settings
            changed = {key for key in before if before[key].get_raw_data() != after[key].get_raw_data()}
            assert changed == {anchor, component}, changed
            meshes = [key for key, obj in before.items() if obj.type.name == 'Mesh']
            textures = [key for key, obj in before.items() if obj.type.name == 'Texture2D']
            assert len(meshes) == len(textures) == 1
            assert all(before[key].get_raw_data() == after[key].get_raw_data() for key in meshes + textures)
            assert hashlib.sha256(Path(original_path).read_bytes()).hexdigest() == hashlib.sha256(source).hexdigest()
            return json.dumps({'changedAnchors':1,'sourceAnchor':[old_position[axis] for axis in 'xyz'],
                'savedAnchor':[actual[axis] for axis in 'xyz'],'expectedAnchor':list(expected),
                'allMeshesAndTexturesByteIdentical':True,'otherRawObjectsByteIdentical':True,
                'meshObjects':len(meshes),'textureObjects':len(textures),'onlyChangedObjectIds':sorted(changed),
                'savedAbsoluteBodyScale':[2.,2.,2.],'oracle':'Independent serialized fixture constants; no production planner or CLI result reuse'})
    """.trimIndent()

    private fun fractionalSaveState(webView: WebView): JSONObject {
        val observed = evaluate(webView, "var inputs=Array.prototype.slice.call(document.querySelectorAll('#viewer-node-fields input[type=number]'));" +
            "var offGrid=inputs.filter(function(input){return input.validity.stepMismatch;}).map(function(input){return {" +
            "kind:input.dataset.viewerNodeKind,axis:input.dataset.axis,value:input.value,step:input.step};});" +
            "if(inputs.some(function(input){var v=input.validity;return v.badInput||v.rangeOverflow||v.rangeUnderflow||v.customError||v.valueMissing;}))" +
            "throw new Error('The fractional regression must contain only spinner step mismatches');" +
            "var position=document.querySelector('[data-viewer-node-kind=\"position\"][data-axis=\"Y\"]')," +
            "rotation=document.querySelector('[data-viewer-node-kind=\"rotation\"][data-axis=\"X\"]')," +
            "scale=document.querySelector('[data-viewer-node-kind=\"scale\"][data-axis=\"Y\"]'),authoring=ModelViewer.getAuthoringState();" +
            "return JSON.stringify({offGridInputs:offGrid,saveEnabled:!document.getElementById('viewer-save').disabled," +
            "unsupported:authoring.unsupported,positionY:Number(position.value),rotationX:Number(rotation.value),scaleY:Number(scale.value)," +
            "positionStep:position.step,rotationStep:rotation.step,scaleStep:scale.step});")
        val offGrid = observed.getJSONArray("offGridInputs")
        val kinds = (0 until offGrid.length()).map { offGrid.getJSONObject(it).getString("kind") }.toSet()
        assertTrue("Real serialized position, rotation and explicit scale must all exceed their spinner increments", kinds.containsAll(listOf("position", "rotation", "scale")))
        assertEquals("0.001", observed.getString("positionStep"))
        assertEquals("1", observed.getString("rotationStep"))
        assertEquals("0.001", observed.getString("scaleStep"))
        assertEquals("Untouched source positions must not be rounded to the spinner step", .1234567, observed.getDouble("positionY"), 1e-7)
        assertEquals("Untouched source rotations must retain their fractional precision", 12.34567, kotlin.math.abs(observed.getDouble("rotationX")), 1e-4)
        assertEquals(1.234567, observed.getDouble("scaleY"), 1e-7)
        assertEquals("Step mismatches alone are valid authoring values", 0, observed.getJSONArray("unsupported").length())
        assertTrue("The real APK must enable Save with only fractional step mismatches", observed.getBoolean("saveEnabled"))
        return observed.put("invalidBodyValueValidation", invalidBodySaveState(webView))
    }

    private fun invalidBodySaveState(webView: WebView): JSONObject = evaluate(webView, """
        var pose=document.getElementById('viewer-adjustments'),body=document.getElementById('viewer-body-adjustments'),
            fields=document.getElementById('viewer-node-fields'),save=document.getElementById('viewer-save'),
            input=document.querySelector('[data-viewer-node-kind="scale"][data-axis="Y"]');
        if(!body.contains(fields)||pose.contains(fields)||body.parentNode!==pose.parentNode||!input||!fields.contains(input))
            throw new Error('The actual bone fields must belong only to the independent Body panel');
        var poseWasOpen=pose.open,bodyWasOpen=body.open,original=input.value;
        try {
            body.open=true;pose.open=false;
            var control=ViewerRigQa.control(input,true);
            if(control.disabled||!control.visible||!control.withinViewport||!control.hittable||control.width<44||control.height<44)
                throw new Error('The actual Body input must be a visible unobstructed 44px target: '+JSON.stringify(control));
            var before=ModelViewer.getAuthoringState();
            if(save.disabled||before.unsupported.length||Number(original)!==1.234567)
                throw new Error('Begin with the exact valid fractional edit and enabled Save');
            input.focus();input.value='0';input.dispatchEvent(new Event('input',{bubbles:true}));
            var invalidAuthoring=ModelViewer.getAuthoringState(),invalid={value:input.value,
                customError:input.validity.customError,stepMismatch:input.validity.stepMismatch,
                ariaInvalid:input.getAttribute('aria-invalid'),saveEnabled:!save.disabled,
                unsupported:invalidAuthoring.unsupported,poseOpen:pose.open,bodyOpen:body.open};
            if(!invalid.customError||invalid.stepMismatch||invalid.ariaInvalid!=='true'||invalid.saveEnabled||
                !invalid.unsupported.length||invalid.poseOpen||!invalid.bodyOpen)
                throw new Error('A truly invalid zero scale must disable Save while Pose remains collapsed: '+JSON.stringify(invalid));
            if(JSON.stringify(invalidAuthoring.edits)!==JSON.stringify(before.edits))
                throw new Error('An invalid number must preserve the last valid persistent edits');
            input.value=original;input.dispatchEvent(new Event('input',{bubbles:true}));
            var restoredAuthoring=ModelViewer.getAuthoringState(),restored={value:input.value,
                customError:input.validity.customError,saveEnabled:!save.disabled,
                unsupported:restoredAuthoring.unsupported,poseOpen:pose.open,bodyOpen:body.open};
            if(restored.value!==original||restored.customError||!restored.saveEnabled||restored.unsupported.length||
                restored.poseOpen||!restored.bodyOpen||JSON.stringify(restoredAuthoring)!==JSON.stringify(before))
                throw new Error('Restoring the exact fractional input must reenable Save without changing edits: '+JSON.stringify(restored));
            return JSON.stringify({control:control,originalValue:original,invalid:invalid,restored:restored,
                independentBodyPanel:true,lastValidEditsPreserved:true});
        } finally {
            if(input.value!==original||input.validity.customError){input.value=original;input.dispatchEvent(new Event('input',{bubbles:true}));}
            pose.open=poseWasOpen;body.open=bodyWasOpen;
        }
    """.trimIndent())

    private fun thighTransform(webView: WebView): JSONObject = evaluate(webView,
        "var bone=ModelViewer.getState().rig.bones.filter(function(bone){return bone.name==='LeftUpLeg'||bone.name.slice(-10)==='/LeftUpLeg';})[0];" +
            "return JSON.stringify({position:bone.position,quaternion:bone.quaternion});")

    private fun assertThighTransformPreserved(before: JSONObject, after: JSONObject) {
        for (kind in listOf("position", "quaternion")) {
            val left = before.getJSONArray(kind); val right = after.getJSONArray(kind)
            assertEquals(left.length(), right.length())
            for (axis in 0 until left.length()) assertEquals("ZIP save/rebuild must preserve untouched source $kind axis $axis",
                left.getDouble(axis), right.getDouble(axis), 1e-8)
        }
    }

    private fun open(webView: WebView, path: String) {
        val previous = evaluate(webView, "return JSON.stringify({id:ModelViewer.getState().modelId||''});").getString("id")
        run(webView, "openModelViewer([" + JSONObject.quote(path) + "]);")
        waitForNewModel(webView, previous, JSONArray().put(path))
        waitForLoaded(webView)
        waitForDom(webView, "the real source-bound editing session") {
            "var p=ModelViewer.getState().persistence,m=ModelViewer.getEditingMetadata();" +
                "return JSON.stringify({ok:!!p&&p.available&&!p.busy&&!!m&&m.available,state:ModelViewer.getState()});"
        }
    }

    private fun openSaved(webView: WebView, result: JSONObject) {
        val previous = evaluate(webView, "return JSON.stringify({id:ModelViewer.getState().modelId||''});").getString("id")
        clickVisible(webView, "viewer-open-saved")
        waitForNewModel(webView, previous, result.getJSONArray("previewPaths"))
        waitForLoaded(webView)
    }

    private fun waitForNewModel(webView: WebView, previous: String, expectedPaths: JSONArray) = waitForDom(webView, "a newly converted output rather than the retained original") {
        "var s=ModelViewer.getState(),expected=" + expectedPaths.toString() + ";" +
            "return JSON.stringify({ok:s.loaded&&!s.loading&&s.modelId!==" + JSONObject.quote(previous) +
            "&&Array.isArray(s.loadedPaths)&&s.loadedPaths.length===expected.length&&" +
            "s.loadedPaths.every(function(path,i){return path===expected[i];}),error:s.error,state:s});"
    }

    private fun waitForLoaded(webView: WebView) = waitForDom(webView, "the genuine saved Unity skin and native framebuffer") {
        "var s=ModelViewer.getState(),p=s.loaded?ModelViewer.renderProbe(33):{ready:false};" +
            "return JSON.stringify({ok:s.loaded&&!s.loading&&!s.contextLost&&!!s.rig&&s.rig.available&&" +
            "s.stats.meshes===1&&s.stats.vertices===6&&s.stats.triangles===4&&p.ready&&p.glError===0&&" +
            "p.nonBackgroundSamples>=3,error:s.error,state:s,probe:p});"
    }

    private fun save(webView: WebView): JSONObject {
        val clicked = clickVisible(webView, "viewer-save")
        assertTrue("Saving must immediately show busy state and disable duplicate requests",
            clicked.getJSONObject("state").getJSONObject("persistence").getBoolean("busy"))
        assertTrue(clicked.getBoolean("disabled"))
        val done = waitForDom(webView, "embedded Python serialization and real SSE completion", 240) {
            "var p=ModelViewer.getState().persistence;return JSON.stringify({ok:!!p&&!p.busy&&" +
                "Array.isArray(p.outputs)&&p.outputs.length>=2&&Array.isArray(p.previewPaths)&&p.previewPaths.length===1&&!!p.recipePath," +
                "error:p&&(p.error||p.status==='error'&&document.getElementById('viewer-save-status').textContent)||'',persistence:p});"
        }
        return done.getJSONObject("persistence")
    }

    private fun saveNamedModPackage(context: Context, webView: WebView, previousResult: JSONObject,
        expectedAuthoring: JSONObject, source: File, sourceBytes: ByteArray, intended: JSONArray,
        sourceThigh: JSONObject): JSONObject {
        val previous = evaluate(webView, "return JSON.stringify({id:ModelViewer.getState().modelId});").getString("id")
        clickVisible(webView, "viewer-reedit-original")
        waitForNewModel(webView, previous, previousResult.getJSONArray("originalPaths"))
        waitForDom(webView, "the original body edits before packaging") {
            "var p=ModelViewer.getState().persistence;return JSON.stringify({ok:!p.busy&&p.status==='restored',error:p.error||''});"
        }
        assertEquals(expectedAuthoring.getJSONArray("edits").toString(),
            evaluate(webView, "return JSON.stringify(ModelViewer.getAuthoringState());").getJSONArray("edits").toString())
        // The neutral fixture has no character identity. Use the real explicit
        // owner selector, and a long Unicode name which exceeds 255 UTF-8 bytes.
        val name = "안드로이드 \"분수\" 모드 · " + "가나다라마바사아자차카타파하".repeat(6) + " 🧪"
        assertTrue(name.length <= 120 && name.toByteArray(Charsets.UTF_8).size > 255)
        val ownerControl = showModField(webView, "viewer-mod-character")
        input(webView, "viewer-mod-character", "6")
        val nameControl = showModField(webView, "viewer-mod-name")
        input(webView, "viewer-mod-name", name, "input")
        val form = evaluate(webView, "var p=ModelViewer.getState().persistence;return JSON.stringify({" +
            "owner:document.getElementById('viewer-mod-character').value,name:p.modName,manual:p.modNameManual});")
        assertEquals("6", form.getString("owner"))
        assertEquals(name, form.getString("name"))
        assertTrue(form.getBoolean("manual"))
        showModField(webView, "viewer-mod-thumbnail-mode")
        input(webView, "viewer-mod-thumbnail-mode", "texture", "change")
        assertEquals("The original ordinary package check must keep its texture thumbnail path", "texture",
            evaluate(webView, "return JSON.stringify(ModelViewer.getState().persistence);").getString("thumbnailMode"))
        val clicked = clickVisible(webView, "viewer-save-mod")
        assertTrue("The real package action must immediately disable duplicate requests",
            clicked.getBoolean("disabled") && clicked.getJSONObject("state").getJSONObject("persistence").getBoolean("busy"))
        val done = waitForDom(webView, "a completed installer ZIP from the embedded Python package action", 240) {
            "var p=ModelViewer.getState().persistence;return JSON.stringify({ok:!p.busy&&p.status==='done'&&!!p.modPackage&&" +
                "!!p.modPackage.packagePath,error:p.error||'',persistence:p});"
        }.getJSONObject("persistence")
        checkOutputs(done, source)
        val publicPackage = done.getJSONObject("modPackage")
        assertEquals(6, publicPackage.getInt("characterId"))
        assertFalse("The UI inspection state must not expose the installation token", publicPackage.has("token"))
        val packageFile = File(publicPackage.getString("packagePath"))
        assertTrue(packageFile.isFile && packageFile.length() > 0)
        assertTrue("The full Unicode display name must fit a portable output filename", packageFile.name.toByteArray(Charsets.UTF_8).size <= 255)
        run(webView, "window.__viewerNativeModReceipt={done:false};fetch('/api/viewer/edit/result/'+" +
            "encodeURIComponent(ModelViewer.getState().persistence.jobId)).then(function(response){" +
            "return response.json().then(function(value){if(!response.ok||value.error)throw new Error(value.error||'Package result failed');return value;});" +
            "}).then(function(value){window.__viewerNativeModReceipt={done:true,value:value};}," +
            "function(error){window.__viewerNativeModReceipt={done:true,error:String(error)};});")
        val full = waitForDom(webView, "the authoritative completed package receipt") {
            "var r=window.__viewerNativeModReceipt;return JSON.stringify({ok:r.done&&!r.error,error:r.error||'',value:r.value});"
        }.getJSONObject("value")
        assertEquals(done.getString("recipePath"), full.getString("recipe_path"))
        assertEquals(done.getJSONArray("previewPaths").toString(), full.getJSONArray("preview_paths").toString())
        val receipt = full.getJSONObject("mod_package")
        assertEquals(packageFile.canonicalPath, File(receipt.getString("package_path")).canonicalPath)
        assertEquals(name, receipt.getString("display_name"))
        assertEquals(6, receipt.getInt("character_id"))
        assertEquals("android", receipt.getString("platform"))
        assertTrue(receipt.getBoolean("installable"))
        assertTrue(receipt.getString("token").matches(Regex("[a-f0-9]{32}")))
        assertEquals(packageFile.length(), receipt.getLong("bytes"))
        assertEquals(sha256(packageFile.readBytes()), receipt.getString("sha256"))
        val spec = JSONObject().put("receipt", receipt).put("previewPaths", done.getJSONArray("previewPaths"))
            .put("recipePath", done.getString("recipePath")).put("state", expectedAuthoring)
            .put("sourceSha256", sha256(sourceBytes)).put("memberSha256", "d468e330e747001096092e33d8bc8e9191096d5c66b9f5723b9f76792e4c23b3")
        val python = EmbeddedPython.instance(context)
        val module = python.getModule("types").callAttr("ModuleType", "_viewer_mod_package_native_qa")
        python.getModule("builtins").callAttr("exec", packageInspectionScript, module.get("__dict__"))
        val inspected = JSONObject(module.callAttr("inspect_json", spec.toString()).toString())
        assertTrue(inspected.getBoolean("safeInstallerArchive"))
        // Preserve the ordinary texture package oracle, then exercise a second
        // real save with source-bound automatic 3D rendering and PNG output.
        val automaticThumbnail = exerciseAutomaticThumbnail(context, webView, source, sourceBytes)
        // Open the installer ZIP itself, then compare its actual serialized skin
        // with the original intended hybrid result using the existing threshold.
        open(webView, packageFile.absolutePath)
        val packagedVertices = vertices(webView)
        assertTrue("The installer ZIP must reproduce the intended hybrid skin", maxDifference(intended, packagedVertices) < 2e-5)
        assertThighTransformPreserved(sourceThigh, thighTransform(webView))
        assertBoneScale(webView, "BreastSize", doubleArrayOf(1.0, 1.0, 1.15))
        assertTrue("Mod packaging must preserve the original fractional ZIP", source.readBytes().contentEquals(sourceBytes))
        assertGameStopped()
        return JSONObject().put("displayName", name).put("explicitOwner", 6).put("ownerControl", ownerControl)
            .put("nameControl", nameControl).put("inspection", inspected).put("sourcePreserved", true)
            .put("automatic3DThumbnail", automaticThumbnail)
            .put("installerZipReopened", true).put("hybridSkinMaximumDifference", maxDifference(intended, packagedVertices))
            .put("scope", "Package-only actual WebView/SSE/bundled Python; no game installation or user database writes")
    }

    private fun exerciseAutomaticThumbnail(context: Context, webView: WebView, source: File, sourceBytes: ByteArray): JSONObject {
        val instrumentation = InstrumentationRegistry.getInstrumentation()
        val assets = instrumentation.context.assets
        for (name in listOf("model-viewer-thumbnail-report.json", "model-viewer-thumbnail.png", "model-viewer-thumbnail-controls.png")) File(context.cacheDir, name).delete()
        run(webView, "if(ModelViewer.getState().layout.expanded)document.getElementById('viewer-expand').click();")
        val helper = assets.open("viewer_thumbnail_qa.js").bufferedReader().use { it.readText() }
        run(webView, helper + ";window.__nativeThumbnailQa={pending:true};NativeThumbnailQa.run({characterId:6,reeditOriginal:true})" +
            ".then(function(result){window.__nativeThumbnailQa={pending:false,result:result};},function(error){window.__nativeThumbnailQa={pending:false,error:String(error.stack||error)};});")
        val observed = waitForDom(webView, "the actual high-quality SDK automatic 3D Mod ZIP save", 300) {
            "var q=window.__nativeThumbnailQa;return JSON.stringify({ok:q&&!q.pending&&!q.error,error:q&&q.error||'',result:q&&q.result});"
        }.getJSONObject("result")
        assertEquals("PASS", observed.getString("status"))
        val checks = observed.getJSONObject("checks")
        assertEquals(10, checks.length())
        for (key in listOf("modeControl", "restoredEdits", "freshSave", "sdkCameraTemplate", "highQuality3D", "sourceRestPose", "previewReceipt", "packageThumbnail", "sourceStatePreserved", "noInstallRequested")) assertTrue(key, checks.getBoolean(key))
        val python = EmbeddedPython.instance(context)
        val module = python.getModule("types").callAttr("ModuleType", "_viewer_thumbnail_native_oracle")
        val oracle = assets.open("viewer_thumbnail_oracle.py").bufferedReader().use { it.readText() }
        python.getModule("builtins").callAttr("exec", oracle, module.get("__dict__"))
        val sdkDirectory = python.getModule("webtools.core.viewer_thumbnails").get("_ASSETS").toString()
        val inspected = JSONObject(module.callAttr("inspect_json", observed.toString(), sdkDirectory, source.absolutePath, sha256(sourceBytes)).toString())
        assertEquals("PASS", inspected.getString("status"))
        assertTrue(inspected.getBoolean("actual_zip_preview_png_byte_identical"))
        assertTrue(inspected.getBoolean("normalized_state_sources_member_template_quality_bound"))
        assertTrue(source.readBytes().contentEquals(sourceBytes))
        observed.put("serialized", inspected).put("sourcePreserved", true)
        File(context.cacheDir, "model-viewer-thumbnail-report.json").writeText(observed.toString(2))
        val png = android.util.Base64.decode(observed.getString("previewPNG").substringAfter(','), android.util.Base64.DEFAULT)
        File(context.cacheDir, "model-viewer-thumbnail.png").writeBytes(png)
        instrumentation.waitForIdleSync()
        val image = instrumentation.uiAutomation.takeScreenshot() ?: throw AssertionError("The actual 3D thumbnail controls must produce a screenshot")
        try { File(context.cacheDir, "model-viewer-thumbnail-controls.png").outputStream().use { assertTrue(image.compress(Bitmap.CompressFormat.PNG, 100, it)) } }
        finally { image.recycle() }
        assertGameStopped()
        println("MODEL_VIEWER_THUMBNAIL_REPORT=$observed")
        return observed
    }

    private fun showModField(webView: WebView, id: String): JSONObject {
        run(webView, "var t=document.getElementById(" + JSONObject.quote(id) + ");" +
            "for(var p=t.parentElement;p;p=p.parentElement)if(p.tagName==='DETAILS')p.open=true;t.scrollIntoView({block:'center'});")
        return waitForDom(webView, "the visible explicit mod option $id", 30) {
            "var t=document.getElementById(" + JSONObject.quote(id) + "),r=t.getBoundingClientRect()," +
                "top=document.elementFromPoint(r.left+r.width/2,r.top+r.height/2);" +
                "return JSON.stringify({ok:!t.disabled&&r.width>=44&&r.height>=44&&r.left>=0&&r.right<=innerWidth&&r.top>=0&&r.bottom<=innerHeight&&" +
                "(top===t||t.contains(top)),id:t.id,width:r.width,height:r.height,visible:!!t.getClientRects().length,hittable:top===t||t.contains(top)});"
        }
    }

    /** Opt-in only: android_release_smoke has just freshly installed public data
     * and created its synthetic KO account. Never enable this on a user device. */
    private fun addToGameAndRestartGo(activity: MainActivity, webView: WebView,
        expectedAuthoring: JSONObject, source: File, sourceBytes: ByteArray): JSONObject {
        val instrumentation = InstrumentationRegistry.getInstrumentation()
        assertEquals("Real installation requires the disposable public CI fixture", "true",
            InstrumentationRegistry.getArguments().getString("allowPublicFixtureInstall"))
        val context = instrumentation.targetContext
        val oldLocale = ServerConfig.gameDataLocales(context)
        val report = JSONObject().put("status", "RUNNING").put("fixture", "Fresh public APK data and synthetic CI account")
        val evidence = File(context.cacheDir, "viewer-add-game-report.json")
        val name = "Native Add Game ${System.nanoTime()}"
        try {
            val previous = evaluate(webView, "return JSON.stringify({id:ModelViewer.getState().modelId,p:ModelViewer.getState().persistence});")
            clickVisible(webView, "viewer-reedit-original")
            waitForNewModel(webView, previous.getString("id"), previous.getJSONObject("p").getJSONArray("originalPaths"))
            waitForDom(webView, "the preserved original restored before real installation") {
                "var p=ModelViewer.getState().persistence;return JSON.stringify({ok:!p.busy&&p.status==='restored',error:p.error||''});"
            }
            assertEquals(expectedAuthoring.getJSONArray("edits").toString(),
                evaluate(webView, "return JSON.stringify(ModelViewer.getAuthoringState());").getJSONArray("edits").toString())
            showModField(webView, "viewer-mod-character"); input(webView, "viewer-mod-character", "6")
            showModField(webView, "viewer-mod-name"); input(webView, "viewer-mod-name", name, "input")
            showModField(webView, "viewer-mod-thumbnail-mode"); input(webView, "viewer-mod-thumbnail-mode", "texture", "change")
            val modelBefore = evaluate(webView, "return JSON.stringify({id:ModelViewer.getState().modelId,body:ModelViewer.getAuthoringState()});")
            // Limit loaded game data to the real Korean user path. Go still
            // regenerates/verifies every GL/JP platform manifest on startup.
            ServerConfig.setGameDataLocales(context, "ko")
            instrumentation.runOnMainSync { activity.findViewById<android.widget.Button>(R.id.btn_toggle).performClick() }
            val before = waitForRealGo("before Add to game")
            report.put("before", before).put("displayName", name)
            evidence.writeText(report.toString(2))
            val clicked = clickVisible(webView, "viewer-add-to-game")
            assertTrue(clicked.getBoolean("disabled") && clicked.getJSONObject("state").getJSONObject("persistence").getBoolean("busy"))
            waitForDom(webView, "real backed-up installation and owned-service restart", 300) {
                "var p=ModelViewer.getState().persistence;return JSON.stringify({ok:!p.busy&&p.status==='done'&&!!p.modPackage,error:p.error||'',persistence:p});"
            }
            run(webView, "window.__nativeInstalledMod={done:false};fetch('/api/viewer/edit/result/'+encodeURIComponent(ModelViewer.getState().persistence.jobId))" +
                ".then(function(r){return r.json().then(function(v){if(!r.ok||v.error)throw new Error(v.error||'Install failed');return v;});})" +
                ".then(function(v){window.__nativeInstalledMod={done:true,value:v};},function(e){window.__nativeInstalledMod={done:true,error:String(e)};});")
            val result = waitForDom(webView, "the actual installation receipt") {
                "var r=window.__nativeInstalledMod;return JSON.stringify({ok:r.done&&!r.error,error:r.error||'',value:r.value});"
            }.getJSONObject("value")
            assertTrue(result.getBoolean("installed"))
            assertTrue("The native owned controller must observe the real running process", result.getBoolean("was_running"))
            val receipt = result.getJSONObject("mod_package")
            assertEquals(6, receipt.getInt("character_id")); assertEquals(name, receipt.getString("display_name"))
            val installed = File(result.getString("installed_package_path"))
            assertEquals(receipt.getLong("bytes"), installed.length())
            assertEquals(receipt.getString("sha256"), sha256(installed.readBytes()))
            val after = waitForRealGo("after Add to game", before.getString("pid"))
            report.put("after", after).put("installedPackageSha256", receipt.getString("sha256"))
            val python = EmbeddedPython.instance(context)
            val module = python.getModule("types").callAttr("ModuleType", "_native_installed_manifest_qa")
            python.getModule("builtins").callAttr("exec", goManifestInspectionScript, module.get("__dict__"))
            val checked = JSONObject(module.callAttr("inspect_json", context.filesDir.absolutePath, name, 6).toString())
            assertEquals(8, checked.getInt("manifestCount"))
            assertTrue(checked.getBoolean("allDeclaredDatabasesAndCiphertextsMatch"))
            assertEquals(6, checked.getInt("characterId"))
            report.put("manifestsAndInstalledCostume", checked)
            val modelAfter = evaluate(webView, "return JSON.stringify({id:ModelViewer.getState().modelId,body:ModelViewer.getAuthoringState()});")
            assertEquals(modelBefore.toString(), modelAfter.toString())
            assertTrue(source.readBytes().contentEquals(sourceBytes))
            report.put("sameModelAndPendingEdits", true).put("sourcePreserved", true).put("status", "PASS")
            return report
        } catch (failure: Throwable) {
            report.put("status", "FAIL").put("error", failure.toString()).put("serverLogTail", Bus.snapshot().takeLast(5000))
            throw failure
        } finally {
            instrumentation.runOnMainSync { ServerService.stop(context) }
            val deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(30)
            while ((realGoPids().isNotEmpty() || Bus.serverRunning || Bus.serverStarting) && System.nanoTime() < deadline) Thread.sleep(100)
            ServerConfig.setGameDataLocales(context, oldLocale)
            report.put("serverStoppedAfterTest", realGoPids().isEmpty() && !Bus.serverRunning && !Bus.serverStarting)
            evidence.writeText(report.toString(2))
            assertGameStopped()
        }
    }

    private fun realGoPids(): List<String> {
        val process = ProcessBuilder("/system/bin/pidof", "libelichika.so").redirectErrorStream(true).start()
        assertTrue(process.waitFor(5, TimeUnit.SECONDS))
        val output = process.inputStream.bufferedReader().use { it.readText().trim() }
        return if (process.exitValue() == 0) output.split(Regex("\\s+")).filter { it.matches(Regex("[0-9]+")) } else emptyList()
    }

    private fun waitForRealGo(phase: String, previousPid: String? = null): JSONObject {
        val started = System.nanoTime()
        val deadline = started + TimeUnit.SECONDS.toNanos(240)
        var last = "No real server process"
        while (System.nanoTime() < deadline) {
            val pids = realGoPids()
            if (pids.size == 1 && pids.single() != previousPid && Bus.serverRunning) {
                val connection = URL("http://127.0.0.1:8080/webui/admin/").openConnection() as HttpURLConnection
                try {
                    connection.connectTimeout = 1500; connection.readTimeout = 1500
                    val status = connection.responseCode
                    val size = if (status == 200) connection.inputStream.use { it.readBytes().size } else 0
                    if (status == 200 && size > 100) return JSONObject().put("pid", pids.single()).put("httpStatus", status)
                        .put("bodyBytes", size).put("readySeconds", (System.nanoTime() - started) / 1e9)
                    last = "HTTP $status, $size bytes, PID $pids"
                } catch (error: Exception) { last = "$pids: ${error.javaClass.simpleName}" }
                finally { connection.disconnect() }
            } else last = "PID $pids, running=${Bus.serverRunning}, starting=${Bus.serverStarting}"
            Thread.sleep(100)
        }
        throw AssertionError("Real Go did not become HTTP-ready $phase: $last\n${Bus.snapshot().takeLast(5000)}")
    }

    private val goManifestInspectionScript = """
        import hashlib, json, re, sqlite3
        from pathlib import Path

        def check_served_catalog(cipher, expected, source):
            # Global download policy can omit alternate mappings in a temporary
            # copy. Verify the exact SQLite bytes published for the client.
            import zlib
            a, b, c = [base ^ int(expected[i:i+8], 16) for i, base in
                       zip((0, 8, 16), (0x49e66da3, 0x59e1e89a, 0x24ebb207))]
            stream = zlib.decompressobj(-15)
            digest, prefix = hashlib.sha1(), bytearray()
            with cipher.open('rb') as handle:
                while block := bytearray(handle.read(65536)):
                    for i in range(len(block)):
                        block[i] ^= (a ^ b ^ c) >> 24
                        a = (a*0x343fd + 0x269ec3) & 0xffffffff
                        b = (b*0x343fd + 0x269ec3) & 0xffffffff
                        c = (c*0x343fd + 0x269ec3) & 0xffffffff
                    clear = stream.decompress(block)
                    prefix.extend(clear[:16-len(prefix)])
                    digest.update(clear)
            assert stream.eof and not stream.unused_data and not stream.unconsumed_tail, cipher
            assert prefix == b'SQLite format 3\0' and digest.hexdigest() == expected, cipher
            with sqlite3.connect('file:'+str(source)+'?mode=ro', uri=True) as db:
                assert db.execute('PRAGMA quick_check').fetchall() == [('ok',)], source

        def inspect_json(root, display_name, expected_owner):
            root = Path(root)
            derived = {}
            clear_hashes, cipher_hashes, groups, rows = {}, {}, {}, []
            for region, languages in [('gl', ['en','ko','zh']), ('jp', ['ja'])]:
                versions = set()
                for platform in ['a','i']:
                    for language in languages:
                        path = root/'assets/db'/region/('masterdata_'+platform+'_'+language)
                        raw = path.read_bytes()
                        assert hashlib.sha1(raw[20:]).digest() == raw[:20]
                        offset = 20
                        def prefix():
                            nonlocal offset
                            length = raw[offset]; offset += 1
                            value = raw[offset:offset+length].decode('ascii'); offset += length
                            return value
                        version, locale = prefix(), prefix()
                        assert re.fullmatch('[a-f0-9]{16}', version) and locale == language
                        versions.add(version)
                        count = raw[offset]; offset += 1
                        references = [(prefix(), prefix()) for _ in range(count)]
                        assert count and len({name for name, _ in references}) == count and len(raw)-offset == count*24
                        for name, expected in references:
                            assert Path(name).name == name and name.endswith('.db') and re.fullmatch('[a-f0-9]{40}', expected)
                            source = path.parent/name
                            if source not in clear_hashes:
                                with source.open('rb') as stream:
                                    assert stream.read(16) == b'SQLite format 3\0'; stream.seek(0)
                                    clear_hashes[source] = hashlib.file_digest(stream, 'sha1').hexdigest()
                            if clear_hashes[source] != expected:
                                assert region == 'gl' and name == 'asset_'+platform+'_'+language+'.db', source
                                cipher = root/'static'/version/name
                                check_served_catalog(cipher, expected, source)
                                derived[name] = {'installed':clear_hashes[source], 'served':expected}
                        for name, _ in references:
                            expected = raw[offset:offset+20].hex(); encoded_size = raw[offset+20:offset+24]; offset += 24
                            size = (((encoded_size[3] << 8) + encoded_size[2]) << 8) + encoded_size[1]
                            size = (size << 7) + encoded_size[0]
                            cipher = root/'static'/version/name
                            if cipher not in cipher_hashes:
                                with cipher.open('rb') as stream: cipher_hashes[cipher] = hashlib.file_digest(stream, 'sha1').hexdigest()
                            assert cipher.stat().st_size == size and cipher_hashes[cipher] == expected
                        assert (root/'static'/version/path.name).read_bytes() == raw
                        rows.append({'region':region, 'platform':platform, 'locale':locale, 'version':version, 'references':count})
                assert len(versions) == 1
                groups[region] = next(iter(versions))
            suits = []
            for region, language in [('gl','en'),('gl','ko'),('gl','zh'),('jp','ja')]:
                directory = root/'assets/db'/region
                with sqlite3.connect('file:'+str(directory/('dictionary_'+language+'_k.db'))+'?mode=ro', uri=True) as db:
                    keys = db.execute('SELECT id FROM m_dictionary WHERE message=?', (display_name,)).fetchall()
                assert len(keys) == 1
                with sqlite3.connect('file:'+str(directory/'masterdata.db')+'?mode=ro', uri=True) as db:
                    found = db.execute('SELECT id,member_m_id FROM m_suit WHERE name=?', ('k.'+keys[0][0],)).fetchall()
                assert len(found) == 1 and found[0][1] == expected_owner
                suits.append(found[0][0])
            assert len(set(suits)) == 1 and len(rows) == 8
            return json.dumps({'manifestCount':len(rows), 'manifests':rows, 'versions':groups,
                'derivedCatalogs':derived,
                'declaredDatabaseChecks':len(clear_hashes), 'ciphertextChecks':len(cipher_hashes),
                'allDeclaredDatabasesAndCiphertextsMatch':True, 'characterId':expected_owner, 'installedSuitId':suits[0],
                'allFourCostumeNamesMatch':True, 'scope':'Declared references only; unreferenced Thai/other databases are not assumed to have cipher outputs'})
    """.trimIndent()

    private val packageInspectionScript = """
        import ast, hashlib, io, json, re, stat, zipfile
        from pathlib import Path, PurePosixPath
        from PIL import Image

        def inspect_json(encoded):
            spec = json.loads(encoded)
            receipt = spec['receipt']
            path = Path(receipt['package_path'])
            data = path.read_bytes()
            assert hashlib.sha256(data).hexdigest() == receipt['sha256']
            assert len(data) == receipt['bytes'] and receipt['character_id'] == 6
            assert receipt['platform'] == 'android' and receipt['installable'] is True
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                infos = archive.infolist()
                names = [entry.filename for entry in infos]
                assert len(names) == len(set(name.casefold() for name in names)) == 3
                for entry in infos:
                    name = PurePosixPath(entry.filename)
                    assert not name.is_absolute() and '..' not in name.parts
                    assert '\\' not in entry.filename and ':' not in entry.filename
                    assert not stat.S_ISLNK(entry.external_attr >> 16)
                config = {}
                for node in ast.parse(archive.read('modinstall.txt').decode('utf-8-sig')).body:
                    assert isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)
                    key = node.targets[0].id
                    assert key not in config
                    config[key] = ast.literal_eval(node.value)
                assert config['chara_id'] == 6
                for key in ['costume_name_en', 'costume_name_ko', 'costume_name_zh', 'costume_name_ja', 'costume_description']:
                    assert config[key] == receipt['display_name']
                model = config['costume_file']
                assert re.fullmatch(r'[a-z0-9]+\.unity', model) and re.search('[a-z]', Path(model).stem)
                assert set(names) == {model, config['thumbnail_file'], 'modinstall.txt'}
                model_bytes = archive.read(model)
                with Image.open(io.BytesIO(archive.read(config['thumbnail_file']))) as image:
                    assert image.format == 'PNG' and 0 < max(image.size) <= 256
                    image.verify()
            assert len(spec['previewPaths']) == 1
            preview = Path(spec['previewPaths'][0])
            with zipfile.ZipFile(preview) as saved:
                members = [entry.filename for entry in saved.infolist() if entry.filename.endswith('.unity')]
                assert len(members) == 1
                assert model_bytes == saved.read(members[0])
            model_sha = hashlib.sha256(model_bytes).hexdigest()
            assert model_sha != spec['memberSha256']
            recipe = json.loads(Path(spec['recipePath']).read_text())
            assert recipe['format'] == 'elichika-viewer-body-edit'
            assert len(recipe['originals']) == 1 and recipe['originals'][0]['sha256'] == spec['sourceSha256']
            assert len(recipe['sources']) == 1 and recipe['sources'][0]['sha256'] == spec['memberSha256']
            expected = {edit['node']: edit for edit in spec['state']['edits']}
            actual = {edit['node']: edit for edit in recipe['state']['edits']}
            assert set(actual) == set(expected) and {edit['method'] for edit in actual.values()} == {'node', 'mesh'}
            for node, edit in expected.items():
                assert actual[node]['method'] == edit['method']
                for key in ['scale', 'position', 'rotation']:
                    if key in edit:
                        assert len(actual[node][key]) == len(edit[key])
                        assert max(abs(a-b) for a,b in zip(actual[node][key], edit[key])) <= 1e-8
            return json.dumps({'safeInstallerArchive': True, 'characterId': 6, 'displayName': receipt['display_name'],
                'packageSha256': receipt['sha256'], 'packageBytes': len(data), 'members': names,
                'modelMember': model, 'modelSha256': model_sha, 'modelMatchesFreshPreview': True,
                'recipeBoundToOriginal': True, 'hybridRecipePreserved': True})
    """.trimIndent()

    private fun checkOutputs(result: JSONObject, source: File): List<File> {
        val outputs = result.getJSONArray("outputs")
        val files = (0 until outputs.length()).map { File(outputs.getString(it)) }
        assertTrue("Both the recipe and modified model must be finished files", files.all { it.isFile && it.length() > 0 })
        val previews = result.getJSONArray("previewPaths")
        val edited = File(previews.getString(0))
        assertTrue("The re-open path must be a completed serialized Unity model", edited.isFile && edited.length() > 0)
        assertFalse("The exporter must never target the original input", edited.canonicalPath == source.canonicalPath)
        assertTrue("The recipe must be one of the completed download outputs", files.any { it.canonicalPath == File(result.getString("recipePath")).canonicalPath })
        assertTrue("The modified model must be one of the completed download outputs", files.any { it.canonicalPath == edited.canonicalPath })
        val originals = result.getJSONArray("originalPaths")
        assertEquals("A restorable original must be kept separately", 1, originals.length())
        val originalCopy = File(originals.getString(0))
        assertTrue("The preserved original must keep the source bytes", originalCopy.isFile && originalCopy.readBytes().contentEquals(source.readBytes()))
        assertFalse("The preserved original must be a separate file", originalCopy.canonicalPath == source.canonicalPath)
        return files
    }

    private fun restore(webView: WebView, recipe: JSONObject) {
        run(webView, "window.__persistenceRestore={done:false};" +
            "fetch('/api/viewer/edit/restore',{method:'POST',headers:{'Content-Type':'application/json'}," +
            "body:JSON.stringify({token:ModelViewer.getEditingMetadata().token,recipe:JSON.parse(" + JSONObject.quote(recipe.toString()) + ")})})" +
            ".then(function(response){return response.json().then(function(value){if(!response.ok)throw new Error(value.error||'Restore failed');return value;});})" +
            ".then(function(value){return Promise.resolve(ModelViewer.restoreAuthoringState(value.state));})" +
            ".then(function(){window.__persistenceRestore={done:true};},function(error){window.__persistenceRestore={done:true,error:String(error)};});")
        waitForDom(webView, "the source-bound portable recipe restore") {
            "return JSON.stringify({ok:window.__persistenceRestore.done&&!window.__persistenceRestore.error,error:window.__persistenceRestore.error||''});"
        }
    }

    private fun vertices(webView: WebView): JSONArray = evaluate(webView,
        "return JSON.stringify(ViewerRigQa.deformedVertices());").getJSONArray("vertices")

    private fun maxDifference(left: JSONArray, right: JSONArray): Double {
        assertEquals("Both real skins must retain the same vertices", left.length(), right.length())
        var maximum = 0.0
        for (vertex in 0 until left.length()) for (axis in 0..2) {
            maximum = maxOf(maximum, kotlin.math.abs(left.getJSONArray(vertex).getDouble(axis) - right.getJSONArray(vertex).getDouble(axis)))
        }
        return maximum
    }

    private fun assertBoneScale(webView: WebView, name: String, expected: DoubleArray) {
        val actual = evaluate(webView, "return JSON.stringify(ViewerRigQa.nodeWorld(" + JSONObject.quote(name) + "));")
            .getJSONArray("localScale")
        for (axis in expected.indices) assertEquals("$name scale axis $axis", expected[axis], actual.getDouble(axis), 2e-5)
    }

    private fun waitForBoneScale(webView: WebView, name: String, expected: DoubleArray) = waitForDom(webView, "the expected $name scale") {
        val values = JSONArray(expected.toList()).toString()
        "var a=ViewerRigQa.nodeWorld(" + JSONObject.quote(name) + ").localScale,e=$values;" +
            "return JSON.stringify({ok:a.every(function(v,i){return Math.abs(v-e[i])<2e-5;}),actual:a});"
    }

    private fun input(webView: WebView, id: String, value: String, event: String = "change") = run(webView,
        "ViewerRigQa.input(" + JSONObject.quote(id) + "," + JSONObject.quote(value) + "," + JSONObject.quote(event) + ");")

    private fun boneInput(webView: WebView, name: String, kind: String, axis: String, value: Number) = run(webView,
        "ViewerRigQa.boneInput(" + JSONObject.quote(name) + "," + JSONObject.quote(kind) + "," + JSONObject.quote(axis) + ",$value);")

    private fun assertEditorGroup(webView: WebView, group: String) {
        val value = evaluate(webView, "var active=document.getElementById('viewer-editor-" + group + "-tab')," +
            "panel=document.getElementById('viewer-editor-" + group + "-panel');" +
            "return JSON.stringify({selected:active.getAttribute('aria-selected'),visible:!panel.hidden," +
            "ownsEditor:panel.contains(document.getElementById('viewer-node-editor'))});")
        assertEquals("The chosen editing area must be the active accessible tab", "true", value.getString("selected"))
        assertTrue("The active editing area must contain the usable shared editor", value.getBoolean("visible") && value.getBoolean("ownsEditor"))
    }

    private fun clickVisible(webView: WebView, id: String): JSONObject {
        run(webView, "var t=document.getElementById(" + JSONObject.quote(id) + ");" +
            "for(var p=t.parentElement;p;p=p.parentElement)if(p.tagName==='DETAILS')p.open=true;t.scrollIntoView({block:'center'});")
        waitForDom(webView, "the visible $id control", 30) {
            "var t=document.getElementById(" + JSONObject.quote(id) + "),r=t.getBoundingClientRect()," +
                "top=document.elementFromPoint(r.left+r.width/2,r.top+r.height/2);" +
                "return JSON.stringify({ok:!t.disabled&&r.width>=44&&r.height>=44&&r.left>=0&&r.right<=innerWidth&&r.top>=0&&r.bottom<=innerHeight&&" +
                "(top===t||t.contains(top)),id:t.id,width:r.width,height:r.height,disabled:t.disabled});"
        }
        return evaluate(webView, "var t=document.getElementById(" + JSONObject.quote(id) + ");t.click();" +
            "return JSON.stringify({state:ModelViewer.getState(),disabled:t.disabled});")
    }

    private fun grantPermissions(context: Context) {
        val instrumentation = InstrumentationRegistry.getInstrumentation()
        val permissions = mutableListOf<String>()
        if (Build.VERSION.SDK_INT <= Build.VERSION_CODES.S_V2) permissions.add(Manifest.permission.READ_EXTERNAL_STORAGE)
        if (Build.VERSION.SDK_INT <= Build.VERSION_CODES.Q) permissions.add(Manifest.permission.WRITE_EXTERNAL_STORAGE)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) permissions.add(Manifest.permission.POST_NOTIFICATIONS)
        for (permission in permissions) if (context.checkSelfPermission(permission) != PackageManager.PERMISSION_GRANTED) {
            instrumentation.uiAutomation.grantRuntimePermission(context.packageName, permission)
        }
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) assertTrue(Environment.isExternalStorageManager())
    }

    private fun assertGameStopped() {
        assertFalse(Bus.serverRunning)
        assertFalse(Bus.serverStarting)
        val process = ProcessBuilder("/system/bin/pidof", "libelichika.so").redirectErrorStream(true).start()
        assertTrue(process.waitFor(5, TimeUnit.SECONDS))
        val output = process.inputStream.bufferedReader().use { it.readText().trim() }
        assertTrue(process.exitValue() in 0..1)
        assertEquals("Editing a model must not launch the game server", "", if (process.exitValue() == 0) output else "")
    }

    private fun waitForWebView(activity: MainActivity): WebView {
        val instrumentation = InstrumentationRegistry.getInstrumentation()
        val deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(300)
        while (System.nanoTime() < deadline) {
            var result: WebView? = null
            instrumentation.runOnMainSync {
                result = descendants(activity.findViewById(R.id.content)).filterIsInstance<WebView>().firstOrNull { it.visibility == View.VISIBLE }
            }
            result?.let { return it }
            if (PyServers.hasPreparationError() && !PyServers.isPreparing()) throw AssertionError(Bus.snapshot().takeLast(1500))
            Thread.sleep(100)
        }
        throw AssertionError("The actual editing tab did not prepare its WebView")
    }

    private fun waitForDom(webView: WebView, description: String, seconds: Long = 240, script: () -> String): JSONObject {
        val deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(seconds)
        var last = JSONObject()
        while (System.nanoTime() < deadline) {
            last = evaluate(webView, script())
            if (last.optString("error").isNotEmpty()) throw AssertionError("$description: $last")
            if (last.optBoolean("ok")) return last
            Thread.sleep(100)
        }
        throw AssertionError("Timed out waiting for $description: $last")
    }

    private fun run(webView: WebView, script: String) = evaluate(webView, script + "\nreturn JSON.stringify({ok:true});")

    private fun evaluate(webView: WebView, body: String): JSONObject {
        val result = AtomicReference<String>()
        val done = CountDownLatch(1)
        InstrumentationRegistry.getInstrumentation().runOnMainSync {
            webView.evaluateJavascript("(function(){try{$body}catch(e){return JSON.stringify({ok:false,error:String(e)});}})();") {
                result.set(it)
                done.countDown()
            }
        }
        assertTrue("The actual WebView JavaScript callback timed out", done.await(15, TimeUnit.SECONDS))
        val decoded = JSONTokener(result.get()).nextValue()
        val value = JSONObject(decoded as? String ?: throw AssertionError("Unexpected JavaScript result: ${result.get()}"))
        if (value.optString("error").isNotEmpty() && value.optBoolean("ok", true).not()) throw AssertionError("Viewer JavaScript failed: $value")
        return value
    }

    private fun descendants(view: View): Sequence<View> = sequence {
        yield(view)
        if (view is ViewGroup) for (index in 0 until view.childCount) yieldAll(descendants(view.getChildAt(index)))
    }

    private fun sha256(bytes: ByteArray): String = MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") { "%02x".format(it) }
}
