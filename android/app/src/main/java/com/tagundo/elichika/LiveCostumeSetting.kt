package com.tagundo.elichika

import android.view.ViewGroup
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.RadioButton
import android.widget.RadioGroup
import android.view.View
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.widget.SwitchCompat
import androidx.core.widget.NestedScrollView

/** The settings dialog of [LiveCostume], and the only place that can turn it on. */
internal object LiveCostumeSetting {
    private const val REFRESH_MILLIS = 2000L

    fun show(builder: AlertDialog.Builder) {
        val context = builder.context
        val padding = (20 * context.resources.displayMetrics.density).toInt()
        val form = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(padding, padding / 2, padding, 0)
        }
        fun paragraph() = TextView(context).apply { setPadding(0, padding / 2, 0, padding / 4) }.also(form::addView)
        paragraph().setText(R.string.live_costume_about)
        val regions = RadioGroup(context).also(form::addView)
        fun choice(label: Int) = RadioButton(context).apply {
            id = View.generateViewId()
            setText(label)
        }.also(regions::addView)
        val gl = choice(R.string.region_gl)
        val jp = choice(R.string.region_jp)
        val switch = SwitchCompat(context).apply { setText(R.string.live_costume_switch) }
        form.addView(switch, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, (48 * context.resources.displayMetrics.density).toInt()))
        val state = paragraph()
        val dialog = builder
            .setTitle(R.string.settings_live_costume)
            .setView(NestedScrollView(context).apply { addView(form) })
            .setPositiveButton(R.string.close, null)
            .setNeutralButton(R.string.live_costume_restore, null)
            .create()

        var filling = false
        fun refresh() {
            val status = LiveCostume.current()
            filling = true
            gl.isEnabled = !status.on
            jp.isEnabled = !status.on
            regions.check(if (LiveCostume.region() == "jp") jp.id else gl.id)
            switch.isChecked = status.on
            filling = false
            switch.isEnabled = status.on || (status.elichikaTrusted && status.game == LiveCostumeTrust.OK)
            state.text = lines(status).joinToString("\n\n") { (id, argument) ->
                if (argument == null) context.getString(id) else context.getString(id, argument)
            }
            dialog.getButton(AlertDialog.BUTTON_NEUTRAL)?.isEnabled = status.file != null
        }
        regions.setOnCheckedChangeListener { _, id ->
            if (!filling && (id == jp.id || id == gl.id)) {
                try {
                    LiveCostume.selectRegion(if (id == jp.id) "jp" else "gl")
                } catch (_: IllegalStateException) {
                    // Display the selection that actually persisted.
                }
                refresh()
            }
        }
        switch.setOnCheckedChangeListener { _, on ->
            if (filling) return@setOnCheckedChangeListener
            try {
                if (on) LiveCostume.switchOn() else LiveCostume.switchOff()
            } catch (_: IllegalStateException) {
                // An app was removed or replaced meanwhile. The refreshed text says which.
            }
            refresh()
        }
        val timer = object : Runnable {
            override fun run() {
                refresh()
                form.postDelayed(this, REFRESH_MILLIS)
            }
        }
        dialog.setOnShowListener {
            // Set here, because a button given to the builder also closes the dialog.
            dialog.getButton(AlertDialog.BUTTON_NEUTRAL).setOnClickListener {
                LiveCostume.restoreFor(LiveCostume.region())
                refresh()
            }
            timer.run()
        }
        dialog.setOnDismissListener { form.removeCallbacks(timer) }
        refresh()
        dialog.show()
    }

    /** What to tell the user, as text ids with at most one argument each. */
    internal fun lines(status: LiveCostumeStatus): List<Pair<Int, Any?>> {
        val lines = mutableListOf<Pair<Int, Any?>>()
        when {
            !status.elichikaTrusted -> lines.add(R.string.live_costume_self_untrusted to null)
            status.game == LiveCostumeTrust.MISSING -> lines.add(R.string.live_costume_game_missing to null)
            status.game == LiveCostumeTrust.UNTRUSTED -> lines.add(R.string.live_costume_game_untrusted to null)
        }
        if (status.on) lines.add(R.string.live_costume_time_left to (status.remainingSeconds + 59) / 60)
        else if (lines.isEmpty()) lines.add(R.string.live_costume_off to null)
        val report = status.report
        // After switching itself off the preview keeps the reason on screen.
        if (!status.on) {
            if (report != null && (report.code == "crashed" || report.code == "unsupported")) lines.add(text(report) to null)
            return lines
        }
        lines.add(status.slot?.let { R.string.live_costume_slot to named(it.label, it.path) }
            ?: (R.string.live_costume_slot_none to null))
        val file = status.file
        lines.add(if (file == null) R.string.live_costume_file_none to null
            else R.string.live_costume_file to named(file.label, file.sha256.take(12)))
        if (report != null) lines.add(text(report) to null)
        else if (file != null) lines.add(R.string.live_costume_waiting to null)
        return lines
    }

    private fun named(label: String, otherwise: String) = label.ifEmpty { otherwise }

    private fun text(report: LiveCostumeReport): Int = when (report.code) {
        "ready" -> R.string.live_costume_report_ready
        "shown" -> R.string.live_costume_report_shown
        "restored" -> R.string.live_costume_report_restored
        "rejected_transfer" -> R.string.live_costume_report_rejected_transfer
        "rejected_bundle" -> R.string.live_costume_report_rejected_bundle
        "rejected_model" -> R.string.live_costume_report_rejected_model
        "reload_failed" -> R.string.live_costume_report_reload_failed
        "crashed" -> if (report.otherFile) R.string.live_costume_report_crashed_earlier else R.string.live_costume_report_crashed
        else -> R.string.live_costume_report_unsupported
    }
}
