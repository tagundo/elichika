package com.tagundo.elichika

import android.app.Activity
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.os.storage.StorageManager
import android.provider.Settings
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.TextView
import android.widget.Toast
import androidx.appcompat.app.AlertDialog
import androidx.core.view.ViewCompat
import androidx.core.widget.NestedScrollView
import androidx.lifecycle.DefaultLifecycleObserver
import androidx.lifecycle.LifecycleOwner
import com.google.android.material.button.MaterialButton
import com.google.android.material.color.MaterialColors
import java.io.File

/**
 * "Find connection problems" and the first-installation steps: one sentence that says
 * what is wrong, and one button that fixes it. ConnectionCheck decides, this only shows
 * the answer and runs the button. Open windows follow the state by themselves, so the
 * answer changes as soon as the player has fixed something or tried the game again.
 */
internal class ConnectionHelp(private val activity: Activity, private val host: Host) : DefaultLifecycleObserver {
    /** The few things only MainActivity can do. */
    interface Host {
        fun dialog(): AlertDialog.Builder
        fun startServer()
        fun runAction(id: String)
        fun openTab(id: String)
        fun requestStorage()
    }

    private val main = Handler(Looper.getMainLooper())
    private var window: Window? = null
    private var visible = false
    private var collecting = false
    private val poll = Runnable { refresh() }

    fun show(setup: Boolean) {
        window?.dialog?.dismiss()
        val opened = Window(setup)
        window = opened
        opened.dialog.setOnDismissListener { if (window === opened) { window = null; main.removeCallbacks(poll) } }
        opened.dialog.show()
        refresh()
    }

    override fun onStart(owner: LifecycleOwner) { visible = true; refresh() }

    override fun onStop(owner: LifecycleOwner) { visible = false; main.removeCallbacks(poll) }

    override fun onDestroy(owner: LifecycleOwner) { window?.dialog?.dismiss(); window = null }

    private fun refresh() {
        main.removeCallbacks(poll)
        if (window == null || !visible || collecting) return
        collecting = true
        val busy = Bus.archiveDownloadProgress != null || ServerService.isBusy()
        val context = activity.applicationContext
        Thread({
            val state = runCatching { ConnectionProbe.collect(context, busy) }.getOrNull()
            main.post {
                collecting = false
                val open = window ?: return@post
                if (state != null) open.render(state)
                if (visible) main.postDelayed(poll, POLL_MS)
            }
        }, "elichika-connection-check").apply { isDaemon = true }.start()
    }

    private inner class Window(private var setup: Boolean) {
        private val builder = host.dialog()
        private val context: Context = builder.context
        private val headline = text(20f, bold = true)
        private val sentence = text(18f, bold = true)
        private val hint = text(14f)
        private val progress = ProgressBar(context, null, android.R.attr.progressBarStyleHorizontal).apply { isIndeterminate = true }
        private val steps = column()
        private val fix = MaterialButton(context).apply { isAllCaps = false; minimumHeight = dp(52); textSize = 16f }
        private val contact = text(13f)
        private val other = link { setup = !setup; dialog.setCanceledOnTouchOutside(!setup); shown = null; last?.let(::render) }
        private val more = link { expanded = !expanded; shown = null; last?.let(::render) }
        private val details = text(12f).apply { setTextIsSelectable(true); typeface = android.graphics.Typeface.MONOSPACE }
        private var expanded = false
        private var last: ConnectionState? = null
        private var shown: List<Any?>? = null

        val dialog: AlertDialog = builder
            .setTitle(title())
            .setView(NestedScrollView(context).apply {
                addView(column().apply {
                    setPadding(dp(24), dp(12), dp(24), dp(8))
                    for (view in listOf(headline, sentence, hint, progress, steps, fix, contact, other, more, details)) {
                        addView(view, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT)
                            .apply { topMargin = dp(if (view === fix) 16 else if (view === more) 0 else 8) })
                    }
                })
            })
            .setNegativeButton(R.string.close, null)
            .create()

        init {
            // A stray touch outside must not lose the first-time steps: Close and Back still leave.
            if (setup) dialog.setCanceledOnTouchOutside(false)
            // Read aloud when the answer changes while the window is open.
            ViewCompat.setAccessibilityLiveRegion(sentence, ViewCompat.ACCESSIBILITY_LIVE_REGION_POLITE)
            sentence.setText(R.string.conn_checking)
            for (view in listOf(headline, hint, steps, fix, contact, other, more, details)) view.visibility = View.GONE
        }

        fun render(state: ConnectionState) {
            last = state
            val cause = ConnectionCheck.cause(state)
            val plan = ConnectionCheck.setup(state, cause)
            val lastContact = state.contact?.lastContactAt ?: 0L
            val detail = if (expanded) ConnectionDetails.text(context, state, cause) else ""
            // Redraw only for a real change, so reading and scrolling are not disturbed.
            val next = listOf(setup, cause, plan, ago(state.now, lastContact), expanded, detail)
            if (next == shown) return
            shown = next
            dialog.setTitle(title())
            // A step that is not about the server has its own sentence and button.
            val step = plan.current.takeIf { setup }
            val special = when {
                setup && step == null -> R.string.setup_all_done to ConnectionFix.OPEN_GAME
                step == SetupStep.STORAGE -> R.string.setup_do_storage to ConnectionFix.GRANT_STORAGE
                step == SetupStep.GAME -> R.string.setup_do_game to ConnectionFix.GET_GAME
                step == SetupStep.INTERNET -> R.string.setup_do_internet to ConnectionFix.OPEN_INTERNET
                step == SetupStep.CONNECT && cause == ConnectionCause.READY -> R.string.setup_do_connect to ConnectionFix.OPEN_GAME
                else -> null
            }
            val action = special?.second ?: cause.fix
            val tone = if (special == null) cause.tone else if (step == null) ConnectionCause.Tone.GOOD else ConnectionCause.Tone.PROBLEM
            show(headline, if (!setup) null else if (plan.current == null) context.getString(R.string.setup_finished) else
                context.getString(R.string.setup_step_of, plan.number, SetupStep.entries.size) + "\n" +
                    context.getString(if (plan.mayOpenGame) R.string.setup_go else R.string.setup_wait))
            show(sentence, context.getString(special?.first ?: sentence(cause)))
            // The setup steps are instructions, not errors.
            sentence.setTextColor(MaterialColors.getColor(sentence, if (tone == ConnectionCause.Tone.PROBLEM && !setup)
                com.google.android.material.R.attr.colorError else com.google.android.material.R.attr.colorOnSurface))
            show(hint, if (special != null) null else hint(cause)?.let(context::getString))
            progress.visibility = if (tone == ConnectionCause.Tone.WAIT) View.VISIBLE else View.GONE
            drawSteps(plan)
            fix.visibility = View.VISIBLE
            fix.setText(label(action))
            fix.setOnClickListener { run(action, cause, state) }
            show(contact, if (setup) null else context.getString(R.string.conn_last_contact, ago(state.now, lastContact)))
            show(other, context.getString(if (setup) R.string.conn_show_check else R.string.conn_show_setup))
            show(more, context.getString(if (expanded) R.string.conn_hide_details else R.string.conn_show_details))
            show(details, detail.ifEmpty { null })
        }

        private fun title() = context.getString(if (setup) R.string.act_setup_steps else R.string.conn_title)

        private fun drawSteps(plan: SetupProgress) {
            steps.visibility = if (setup) View.VISIBLE else View.GONE
            steps.removeAllViews()
            if (setup) for (step in SetupStep.entries) {
                val (mark, state) = when (step) {
                    in plan.done -> "✓" to R.string.setup_state_done
                    plan.current -> "▶" to R.string.setup_state_now
                    else -> "○" to R.string.setup_state_later
                }
                steps.addView(text(15f, bold = step == plan.current).apply {
                    val name = context.getString(when (step) {
                        SetupStep.STORAGE -> R.string.setup_storage
                        SetupStep.GAME -> R.string.setup_game
                        SetupStep.SERVER -> R.string.setup_server
                        SetupStep.INTERNET -> R.string.setup_internet
                        SetupStep.CONNECT -> R.string.setup_connect
                    })
                    text = "$mark  ${step.ordinal + 1}. $name"
                    contentDescription = "${step.ordinal + 1}. $name, ${context.getString(state)}"
                    setPadding(0, dp(4), 0, dp(4))
                    if (step != plan.current) alpha = .7f
                })
            }
        }

        private fun show(view: TextView, value: String?) {
            view.visibility = if (value == null) View.GONE else View.VISIBLE
            if (view.text.toString() != value.orEmpty()) view.text = value.orEmpty()
        }

        private fun ago(now: Long, at: Long): String = when {
            at <= 0L -> context.getString(R.string.conn_never)
            now - at < 60_000L -> context.getString(R.string.conn_just_now)
            now - at < 3_600_000L -> context.getString(R.string.conn_minutes_ago, ((now - at) / 60_000L).toInt())
            now - at < 86_400_000L -> context.getString(R.string.conn_hours_ago, ((now - at) / 3_600_000L).toInt())
            else -> android.text.format.DateFormat.getMediumDateFormat(context).format(java.util.Date(at))
        }

        private fun text(size: Float, bold: Boolean = false) = TextView(context).apply {
            textSize = size
            setTextColor(MaterialColors.getColor(context, com.google.android.material.R.attr.colorOnSurface, 0))
            if (bold) setTypeface(typeface, android.graphics.Typeface.BOLD)
            // Keep Korean and Japanese words together where Android can.
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                lineBreakWordStyle = android.graphics.text.LineBreakConfig.LINE_BREAK_WORD_STYLE_PHRASE
            }
        }

        private fun column() = LinearLayout(context).apply { orientation = LinearLayout.VERTICAL }

        private fun link(action: () -> Unit) =
            MaterialButton(context, null, com.google.android.material.R.attr.borderlessButtonStyle).apply {
                isAllCaps = false
                gravity = Gravity.START or Gravity.CENTER_VERTICAL
                minimumHeight = dp(48)
                insetTop = 0
                insetBottom = 0
                setPaddingRelative(0, paddingTop, 0, paddingBottom)
                setOnClickListener { action() }
            }

        private fun dp(value: Int): Int = (value * context.resources.displayMetrics.density).toInt()
    }

    private fun run(fix: ConnectionFix, cause: ConnectionCause, state: ConnectionState) {
        val done = runCatching {
            when (fix) {
                ConnectionFix.CHECK_AGAIN -> Unit
                ConnectionFix.START_SERVER -> host.startServer()
                ConnectionFix.RESTART_SERVER -> restart()
                ConnectionFix.GRANT_STORAGE -> host.requestStorage()
                ConnectionFix.FREE_SPACE -> open(Intent(StorageManager.ACTION_MANAGE_STORAGE), Intent(Settings.ACTION_INTERNAL_STORAGE_SETTINGS))
                ConnectionFix.OPEN_INTERNET -> open(Intent(Settings.Panel.ACTION_INTERNET_CONNECTIVITY), Intent(Settings.ACTION_WIFI_SETTINGS))
                ConnectionFix.GET_FILES -> { close(); host.runAction("download_packs") }
                ConnectionFix.REPAIR_FILES -> { close(); host.runAction("download_archive") }
                ConnectionFix.LOAD_ALL_LANGUAGES -> {
                    ServerConfig.setGameDataLocales(activity, ConnectionCheck.ALL_LANGUAGES)
                    restart()
                }
                ConnectionFix.RESET_ADDRESS -> {
                    ServerConfig.update(activity.filesDir) { it.put("server_address", "0.0.0.0:${ConnectionProbe.GAME_PORT}") }
                    restart()
                }
                ConnectionFix.REPAIR_CONFIG -> {
                    setAsideBrokenConfig(activity.filesDir)
                    ConnectionMemory.repaired(activity)
                    host.startServer()
                }
                ConnectionFix.CLOSE_OTHER -> {
                    val termux = cause == ConnectionCause.OTHER_ELICHIKA && GameApps.has(activity, GameApps.TERMUX)
                    if (termux) open(Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.parse("package:" + GameApps.TERMUX)))
                    else open(Intent(Settings.ACTION_MANAGE_APPLICATIONS_SETTINGS), Intent(Settings.ACTION_APPLICATION_SETTINGS))
                }
                ConnectionFix.OPEN_ACCOUNTS -> { close(); host.openTab("account") }
                ConnectionFix.OPEN_CONTENT -> { close(); host.openTab("server-content") }
                ConnectionFix.OPEN_GAME -> openGame(state)
                ConnectionFix.GET_GAME -> openReleases()
            }
        }
        done.exceptionOrNull()?.let {
            Bus.log("[error] " + it.javaClass.simpleName)
            Toast.makeText(activity, R.string.conn_fix_failed, Toast.LENGTH_LONG).show()
        }
        refresh()
    }

    private fun close() { window?.dialog?.dismiss() }

    /** The service itself waits for the old process before it starts the new one. */
    private fun restart() {
        if (Bus.serverRunning) {
            ServerService.stop(activity)
            ServerService.start(activity)
        } else host.startServer()
    }

    fun openReleases() = open(Intent(Intent.ACTION_VIEW, Uri.parse(GAME_PAGE)))

    private fun open(vararg choices: Intent) {
        if (choices.none { choice -> runCatching { activity.startActivity(choice) }.isSuccess }) {
            Toast.makeText(activity, R.string.conn_cannot_open, Toast.LENGTH_LONG).show()
        }
    }

    private fun openGame(state: ConnectionState) {
        val games = state.games
        val recent = games.firstOrNull { it.region == state.contact?.region }
        when {
            games.isEmpty() -> openReleases()
            games.size == 1 || recent != null -> launch(recent ?: games.first())
            else -> host.dialog().setTitle(R.string.conn_choose_game)
                .setItems(games.map { activity.getString(if (it.region == "jp") R.string.conn_game_jp else R.string.conn_game_gl) }
                    .toTypedArray()) { _, which -> launch(games[which]) }
                .setNegativeButton(R.string.close, null).show()
        }
    }

    private fun launch(game: InstalledGame) {
        val intent = GameApps.launchIntent(activity, game)
        if (intent == null) { Toast.makeText(activity, R.string.conn_cannot_open, Toast.LENGTH_LONG).show(); return }
        // From here on, silence means the game did not find this server.
        ConnectionMemory.gameOpened(activity)
        open(intent)
    }

    private fun label(fix: ConnectionFix): Int = when (fix) {
        ConnectionFix.CHECK_AGAIN -> R.string.conn_fix_check_again
        ConnectionFix.START_SERVER -> R.string.conn_fix_start_server
        ConnectionFix.RESTART_SERVER -> R.string.conn_fix_restart_server
        ConnectionFix.GRANT_STORAGE -> R.string.conn_fix_grant_storage
        ConnectionFix.FREE_SPACE -> R.string.conn_fix_free_space
        ConnectionFix.OPEN_INTERNET -> R.string.conn_fix_open_internet
        ConnectionFix.GET_FILES -> R.string.conn_fix_get_files
        ConnectionFix.REPAIR_FILES -> R.string.conn_fix_repair_files
        ConnectionFix.LOAD_ALL_LANGUAGES -> R.string.conn_fix_load_all_languages
        ConnectionFix.RESET_ADDRESS -> R.string.conn_fix_reset_address
        ConnectionFix.REPAIR_CONFIG -> R.string.conn_fix_repair_config
        ConnectionFix.CLOSE_OTHER -> R.string.conn_fix_close_other
        ConnectionFix.OPEN_ACCOUNTS -> R.string.conn_fix_open_accounts
        ConnectionFix.OPEN_CONTENT -> R.string.conn_fix_open_content
        ConnectionFix.OPEN_GAME -> R.string.conn_fix_open_game
        ConnectionFix.GET_GAME -> R.string.conn_fix_get_game
    }

    private fun sentence(cause: ConnectionCause): Int = when (cause) {
        ConnectionCause.PREPARING -> R.string.conn_preparing
        ConnectionCause.LOADING -> R.string.conn_loading
        ConnectionCause.TASK_RUNNING -> R.string.conn_task_running
        ConnectionCause.NOT_STARTED -> R.string.conn_not_started
        ConnectionCause.PHONE_STOPPED_IT -> R.string.conn_phone_stopped_it
        ConnectionCause.TIMER_STOPPED_IT -> R.string.conn_timer_stopped_it
        ConnectionCause.TASK_STOPPED_IT -> R.string.conn_task_stopped_it
        ConnectionCause.CRASHED -> R.string.conn_crashed
        ConnectionCause.TOOK_TOO_LONG -> R.string.conn_took_too_long
        ConnectionCause.PREPARE_FAILED -> R.string.conn_prepare_failed
        ConnectionCause.COSTUME_RECOVERY -> R.string.conn_costume_recovery
        ConnectionCause.CONFIG_BROKEN -> R.string.conn_config_broken
        ConnectionCause.DATA_BROKEN -> R.string.conn_data_broken
        ConnectionCause.OTHER_ELICHIKA -> R.string.conn_other_elichika
        ConnectionCause.OTHER_APP -> R.string.conn_other_app
        ConnectionCause.DISK_FULL -> R.string.conn_disk_full
        ConnectionCause.ADDRESS_CHANGED -> R.string.conn_address_changed
        ConnectionCause.GLOBAL_GAME_JAPANESE_DATA -> R.string.conn_global_game_japanese_data
        ConnectionCause.JAPANESE_GAME_GLOBAL_DATA -> R.string.conn_japanese_game_global_data
        ConnectionCause.GAME_LANGUAGE -> R.string.conn_game_language
        ConnectionCause.WRONG_GAME -> R.string.conn_wrong_game
        ConnectionCause.ACCOUNT_MISSING -> R.string.conn_account_missing
        ConnectionCause.ACCOUNT_REFUSED -> R.string.conn_account_refused
        ConnectionCause.LOGIN_AGAIN -> R.string.conn_login_again
        ConnectionCause.TOO_SLOW -> R.string.conn_too_slow
        ConnectionCause.SERVER_ERROR -> R.string.conn_server_error
        ConnectionCause.FEATURE_MISSING -> R.string.conn_feature_missing
        ConnectionCause.STORAGE_DENIED -> R.string.conn_storage_denied
        ConnectionCause.OFFLINE -> R.string.conn_offline
        ConnectionCause.FILES_MISSING -> R.string.conn_files_missing
        ConnectionCause.FILE_SOURCE_DOWN -> R.string.conn_file_source_down
        ConnectionCause.FILES_BROKEN -> R.string.conn_files_broken
        ConnectionCause.GAME_MISSING -> R.string.conn_game_missing
        ConnectionCause.GAME_ELSEWHERE -> R.string.conn_game_elsewhere
        ConnectionCause.GAME_SILENT -> R.string.conn_game_silent
        ConnectionCause.READY -> R.string.conn_ready
        ConnectionCause.ALL_GOOD -> R.string.conn_all_good
    }

    private fun hint(cause: ConnectionCause): Int? = when (cause) {
        ConnectionCause.PHONE_STOPPED_IT -> R.string.conn_hint_phone_stopped_it
        ConnectionCause.COSTUME_RECOVERY -> R.string.conn_hint_costume_recovery
        ConnectionCause.CONFIG_BROKEN -> R.string.conn_hint_config_broken
        ConnectionCause.DATA_BROKEN -> R.string.conn_hint_data_broken
        ConnectionCause.OTHER_ELICHIKA, ConnectionCause.OTHER_APP -> R.string.conn_hint_close_other
        ConnectionCause.GAME_LANGUAGE -> R.string.conn_hint_game_language
        ConnectionCause.ACCOUNT_MISSING, ConnectionCause.ACCOUNT_REFUSED -> R.string.conn_hint_account
        ConnectionCause.GAME_SILENT -> R.string.conn_hint_game_silent
        ConnectionCause.READY, ConnectionCause.TOO_SLOW -> R.string.conn_hint_ready
        ConnectionCause.ALL_GOOD -> R.string.conn_hint_all_good
        else -> null
    }

    companion object {
        private const val POLL_MS = 3_000L
        /** The README points players to the same page for the clients made for this server. */
        private const val GAME_PAGE = "https://github.com/tagundo/elichika/releases"
        private val savedPassword = Regex("(\"admin_password\"\\s*:\\s*\")(?:\\\\.|[^\"\\\\])*")

        /** Keeps a copy for a report, without the admin password. A readable file is left alone. */
        internal fun setAsideBrokenConfig(root: File) {
            val file = File(root, "config.json")
            if (!file.exists() || runCatching { ServerConfig.read(root) }.isSuccess) return
            File(root, "config.json.broken").writeText(savedPassword.replace(file.readText(), "$1"))
            check(file.delete()) { "config.json could not be replaced" }
        }
    }
}
