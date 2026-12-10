package com.tagundo.elichika.mv;

import android.app.Activity;
import android.app.Application;
import android.content.res.Configuration;
import android.graphics.Color;
import android.graphics.Rect;
import android.graphics.drawable.ColorDrawable;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.os.Message;
import android.os.Messenger;
import android.os.Process;
import android.os.RemoteException;
import android.util.Log;
import android.view.Display;
import android.view.Surface;
import android.view.SurfaceView;
import android.view.View;
import android.view.Window;
import android.view.WindowManager;
import android.widget.FrameLayout;

import org.json.JSONArray;
import org.json.JSONException;

import static com.tagundo.elichika.mv.OriginalMvWorkerMessages.*;

/** A touch-through stock Unity window in the editor's existing task. */
public final class OriginalMvWorkerActivity extends Activity {
    private final Handler main = new Handler(Looper.getMainLooper());
    private final Messenger incoming = new Messenger(new Handler(Looper.getMainLooper(), this::receive));
    private final IBinder.DeathRecipient ownerLost = () -> main.post(this::finish);
    private final Runnable poll = this::poll;
    private final Runnable placeAfterLayout = this::place;
    private final Runnable ownerStartupTimeout = this::finish;
    private final Rect requestedBounds = new Rect(), placedBounds = new Rect();
    private final int[] windowPosition = new int[2];
    private FrameLayout frame;
    private OriginalMvEditorSession engine;
    private Surface ownerOutput;
    private Messenger owner;
    private String token;
    private int displayId, taskId;
    private long latestCommand, rejectedCommand;
    private long latestCamera, rejectedCamera;
    private boolean workerProcess, ownerLinked, resumed, requested, finished;
    private boolean firstFrameReported;

    @SuppressWarnings("deprecation")
    @Override protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        workerProcess = (getPackageName() + ":original_mv").equals(Application.getProcessName());
        final Bundle inputs = getIntent().getExtras();
        if (!workerProcess || inputs == null) { finish(); return; }
        token = inputs.getString(SESSION);
        displayId = inputs.getInt(DISPLAY, Display.INVALID_DISPLAY);
        taskId = inputs.getInt(TASK, -1);
        final int[] target = inputs.getIntArray(TARGET);
        final int qualityMode = inputs.getInt(QUALITY_MODE);
        final String stockCatalogToken = inputs.getString(STOCK_CATALOG_TOKEN);
        final String requestedLineup = inputs.getString(LINEUP);
        final IBinder endpoint = inputs.getBinder(OWNER);
        if (!ownsWindow() || token == null || token.length() != 36 || endpoint == null ||
                target == null || target.length != 5 || target[0] <= 0 ||
                target[1] <= 0 || target[2] < 0 || target[3] <= 0 || !validDeckType(target[4]) ||
                (qualityMode != 0 && !validQualityMode(qualityMode)) ||
                (inputs.containsKey(LINEUP) && (requestedLineup == null || requestedLineup.length() > 1536 ||
                        NativeMvActivity.hasPrivateFixture(this))) ||
                (inputs.containsKey(STOCK_CATALOG_TOKEN) &&
                        (!validStockCatalogToken(stockCatalogToken) || NativeMvActivity.hasPrivateFixture(this)))) {
            finish();
            return;
        }
        final String lineup;
        try {
            lineup = requestedLineup == null ? null : validatedLineup(new JSONArray(requestedLineup));
        } catch (JSONException invalid) {
            finish();
            return;
        }
        owner = new Messenger(endpoint);
        try {
            endpoint.linkToDeath(ownerLost, 0);
            ownerLinked = true;
        } catch (RemoteException gone) {
            finish();
            return;
        }
        configureViewportWindow();
        frame = new FrameLayout(this);
        frame.addOnLayoutChangeListener((view, l, t, r, b, oldL, oldT, oldR, oldB) -> {
            main.removeCallbacks(placeAfterLayout);
            // Install the child after Android has finished laying out its parent.
            main.post(placeAfterLayout);
        });
        frame.setOnApplyWindowInsetsListener((view, insets) -> {
            main.removeCallbacks(placeAfterLayout);
            main.post(placeAfterLayout);
            return view.onApplyWindowInsets(insets);
        });
        setContentView(frame);
        engine = new OriginalMvEditorSession(this, frame, this::visible, this::engineStateChanged);
        engine.prepare(target[0], target[1], target[2], target[3], target[4], qualityMode, false, stockCatalogToken, lineup);
        final Bundle connected = new Bundle();
        connected.putInt("pid", Process.myPid());
        if (!send(owner, token, CONNECTED, connected, incoming)) { finish(); return; }
        main.postDelayed(ownerStartupTimeout, 5000);
        Log.i(TAG, "MV_WORKER CONNECTED pid=" + Process.myPid() + " task=" + taskId + " display=" + displayId);
    }

    @SuppressWarnings("deprecation")
    private void configureViewportWindow() {
        final Window window = getWindow();
        window.setBackgroundDrawable(new ColorDrawable(Color.TRANSPARENT));
        window.addFlags(WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE | WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE);
        window.clearFlags(WindowManager.LayoutParams.FLAG_DIM_BEHIND);
        // The viewport arrives in screen coordinates; keep the worker's transparent
        // content in that space even while Android is applying system bar insets.
        if (Build.VERSION.SDK_INT >= 30) window.setDecorFitsSystemWindows(false);
        else window.getDecorView().setSystemUiVisibility(View.SYSTEM_UI_FLAG_LAYOUT_STABLE |
                View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN | View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION);
    }

    private boolean receive(Message message) {
        if (!isOwner(message, token) || engine == null || finished) return true;
        final Bundle data = message.getData();
        switch (message.what) {
            case RESUME -> {
                main.removeCallbacks(ownerStartupTimeout);
                requested = true;
                if (visible()) {
                    place();
                    engine.resume();
                }
                main.removeCallbacks(poll);
                main.post(poll);
            }
            case PAUSE -> { pausePlayer(); hideViewport(); }
            case VIEWPORT -> setViewport(data);
            case OUTPUT_SURFACE -> setOwnerOutput(data);
            case COMMAND, EDITS -> command(message.what, data);
            case CAMERA -> camera(data);
            case PACKS_READY -> engine.packsReady();
            case SUSPEND -> {
                Log.i(TAG, "MV_WORKER PLAYER_PAUSE_BEGIN");
                pausePlayer();
                hideViewport();
                Log.i(TAG, "MV_WORKER PLAYER_PAUSE_RETURNED");
                send(owner, token, SUSPENDED, null, null);
                finish();
            }
            case FINISH -> finish();
            default -> { }
        }
        return true;
    }

    private void camera(Bundle data) {
        final long id = data.getLong("request");
        if (id <= latestCamera) return;
        latestCamera = id;
        if (!engine.camera(id, data.getFloatArray("pose"))) rejectedCamera = id;
    }

    private void command(int operation, Bundle data) {
        final long id = data.getLong("request");
        if (id <= latestCommand) return;
        latestCommand = id;
        boolean accepted = false;
        if (operation == COMMAND) {
            final int action = data.getInt("action");
            final double time = data.getDouble("time");
            accepted = action >= 1 && action <= 3 && Double.isFinite(time) && time >= 0 &&
                    engine.command(action, id, time);
        } else {
            final OriginalMvEditorSession.TimelineEdit[] edits = readEdits(data);
            accepted = edits != null && engine.previewEdits(id, edits);
        }
        if (!accepted) {
            rejectedCommand = id;
            send(owner, token, SNAPSHOT, snapshot(engine.snapshot(), rejectedCommand), null);
        }
    }

    private void poll() {
        if (finished || engine == null || !requested) return;
        reportFirstFrame();
        final Bundle state = snapshot(engine.snapshot(), rejectedCommand);
        putCameraSnapshot(state, engine.cameraSnapshot(), rejectedCamera);
        if (!send(owner, token, SNAPSHOT, state, null)) {
            finish();
            return;
        }
        main.postDelayed(poll, 80);
    }

    private void engineStateChanged(boolean ready, boolean failed) {
        if (finished) return;
        if (ready) reportFirstFrame();
        else if (failed) send(owner, token, FAILED, null, null);
    }

    private void reportFirstFrame() {
        if (firstFrameReported || !visible() || !engine.ready()) return;
        final SurfaceView surface = NativeMvActivity.findSurface(frame);
        if (surface == null || !surface.getHolder().getSurface().isValid()) return;
        final int width = surface.getWidth(), height = surface.getHeight();
        if (width < 2 || height < 2) return;
        final Bundle captured = snapshot(engine.snapshot(), rejectedCommand);
        captured.putInt("width", width);
        captured.putInt("height", height);
        if (send(owner, token, FRAME, captured, null)) {
            firstFrameReported = true;
            Log.i(TAG, "MV_WORKER ORIGINAL_FIRST_FRAME pid=" + Process.myPid() +
                    " width=" + width + " height=" + height);
        }
    }

    @SuppressWarnings("deprecation")
    private boolean ownsWindow() {
        final Display display = getWindowManager().getDefaultDisplay();
        return display != null && displayId == display.getDisplayId() && taskId == getTaskId();
    }

    private boolean visible() {
        return requested && (resumed || ownerOutput != null) && !finished && !isFinishing() && ownsWindow();
    }

    @SuppressWarnings("deprecation")
    private void setOwnerOutput(Bundle data) {
        final Surface next = data.getParcelable("surface");
        if (next != null && !next.isValid()) { next.release(); return; }
        if (!engine.setExternalOutput(next)) {
            if (next != null) next.release();
            send(owner, token, FAILED, null, null);
            return;
        }
        if (ownerOutput != null) ownerOutput.release();
        ownerOutput = next;
        if (next == null) {
            if (!resumed) {
                engine.pause();
                hideViewport();
            }
            return;
        }
        if (visible()) {
            place();
            engine.resume();
        }
        final Bundle response = new Bundle();
        response.putInt("generation", data.getInt("generation"));
        Log.i(TAG, "MV_WORKER OWNER_SURFACE_ATTACHED pid=" + Process.myPid());
        send(owner, token, OUTPUT_ATTACHED, response, null);
    }

    private void setViewport(Bundle data) {
        final int[] bounds = data.getIntArray("bounds");
        if (bounds == null || bounds.length != 4) return;
        requestedBounds.set(bounds[0], bounds[1], bounds[2], bounds[3]);
        place();
    }

    private void place() {
        if (engine == null || !visible()) return;
        final Rect clipped = new Rect(requestedBounds);
        if (ownerOutput == null) {
            frame.getLocationOnScreen(windowPosition);
            final int x = windowPosition[0], y = windowPosition[1];
            if (!clipped.intersect(x, y, x + frame.getWidth(), y + frame.getHeight())) clipped.setEmpty();
            if (clipped.width() >= 2 && clipped.height() >= 2) {
                engine.place(clipped.left - x, clipped.top - y, clipped.width(), clipped.height());
            }
        }
        if (clipped.width() < 2 || clipped.height() < 2) {
            hideViewport();
            return;
        }
        if (!placedBounds.equals(clipped)) {
            placedBounds.set(clipped);
            Log.i(TAG, "MV_WORKER VIEWPORT pid=" + Process.myPid() + " x=" + clipped.left + " y=" + clipped.top +
                    " width=" + clipped.width() + " height=" + clipped.height());
        }
    }

    private void hideViewport() {
        if (!placedBounds.isEmpty()) Log.i(TAG, "MV_WORKER VIEWPORT_HIDDEN pid=" + Process.myPid());
        placedBounds.setEmpty();
        engine.hide();
    }

    private void pausePlayer() {
        requested = false;
        if (engine != null) engine.pause();
        main.removeCallbacks(poll);
    }

    @Override protected void onResume() {
        super.onResume();
        if (!ownsWindow()) { finish(); return; }
        resumed = true;
        if (engine != null && requested) {
            place();
            engine.resume();
        }
    }

    @Override protected void onPause() {
        resumed = false;
        if (engine != null && ownerOutput == null) { engine.pause(); hideViewport(); }
        super.onPause();
    }

    @Override public void onConfigurationChanged(Configuration configuration) {
        super.onConfigurationChanged(configuration);
        if (!ownsWindow()) { finish(); return; }
        if (engine != null) engine.setConfiguration(configuration);
    }

    @Override public void onLowMemory() {
        super.onLowMemory();
        if (engine != null) engine.onLowMemory();
    }

    @Override protected void onDestroy() {
        finished = true;
        main.removeCallbacksAndMessages(null);
        if (engine != null) engine.close();
        if (ownerOutput != null) ownerOutput.release();
        if (owner != null) {
            if (ownerLinked) owner.getBinder().unlinkToDeath(ownerLost, 0);
        }
        super.onDestroy();
        // Unity's stock player can only be constructed once in this process.
        if (workerProcess) Process.killProcess(Process.myPid());
    }

    @SuppressWarnings("deprecation")
    @Override public void finish() {
        super.finish();
        overridePendingTransition(0, 0);
    }
}
