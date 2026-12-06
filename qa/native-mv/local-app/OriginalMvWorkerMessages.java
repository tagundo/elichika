package com.tagundo.elichika.mv;

import android.os.Bundle;
import android.os.Message;
import android.os.Messenger;
import android.os.Process;
import android.os.RemoteException;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

final class OriginalMvWorkerMessages {
    static final String TAG = "ElichikaNativeMV";
    static final String SESSION = "session";
    static final String OWNER = "owner";
    static final String DISPLAY = "display";
    static final String TASK = "task";
    static final String TARGET = "target";
    static final String LINEUP = "lineup";
    static final String QUALITY_MODE = "qualityMode";
    static final String STOCK_CATALOG_TOKEN = "stockCatalogToken";

    static final int CONNECTED = 1, SNAPSHOT = 2, FRAME = 3, FAILED = 4, SUSPENDED = 5, OUTPUT_ATTACHED = 6;
    static final int RESUME = 11, PAUSE = 12, COMMAND = 13, EDITS = 14, SUSPEND = 15, FINISH = 16, VIEWPORT = 17;
    static final int OUTPUT_SURFACE = 18, CAMERA = 19, PACKS_READY = 20;
    static final int EDIT_LIMIT = 8;
    static final int MAX_EDIT_KIND = 5;

    private OriginalMvWorkerMessages() {}

    static final int ORIGINAL_DECK = 1, CUSTOM_DECK = 2;

    static boolean validDeckType(int type) { return type == ORIGINAL_DECK || type == CUSTOM_DECK; }

    static boolean validQualityMode(int mode) { return mode == 10 || mode == 20 || mode == 30 || mode == 40; }

    static boolean validStockCatalogToken(String token) { return token != null && token.matches("[a-f0-9]{32}"); }

    static String validatedLineup(JSONArray source) throws JSONException {
        if (source.length() < 1 || source.length() > 12) throw new JSONException("Invalid MV preview lineup size");
        final JSONArray result = new JSONArray();
        int previous = 0;
        for (int i = 0; i < source.length(); i++) {
            final JSONObject slot = source.getJSONObject(i);
            final int position = lineupInteger(slot, "position", 12);
            if (slot.length() != 4 || position <= previous) throw new JSONException("Invalid MV preview slot");
            previous = position;
            result.put(new JSONObject().put("position", position)
                    .put("memberId", lineupInteger(slot, "memberId", Integer.MAX_VALUE))
                    .put("suitId", lineupInteger(slot, "suitId", Integer.MAX_VALUE))
                    .put("viewStatus", lineupInteger(slot, "viewStatus", 2)));
        }
        return result.toString();
    }

    private static int lineupInteger(JSONObject slot, String field, int maximum) throws JSONException {
        final Object raw = slot.get(field);
        if (!(raw instanceof Number number)) throw new JSONException("Invalid MV preview lineup value");
        final double value = number.doubleValue();
        if (!Double.isFinite(value) || value < 1 || value > maximum || Math.rint(value) != value) {
            throw new JSONException("Invalid MV preview lineup value");
        }
        return (int) value;
    }

    static boolean isOwner(Message message, String token) {
        return token != null && message.sendingUid == Process.myUid() &&
                token.equals(message.getData().getString(SESSION));
    }

    static boolean send(Messenger destination, String token, int operation, Bundle data, Messenger reply) {
        if (destination == null || token == null) return false;
        final Message message = Message.obtain(null, operation);
        final Bundle payload = data == null ? new Bundle() : data;
        payload.putString(SESSION, token);
        message.setData(payload);
        message.replyTo = reply;
        try {
            destination.send(message);
            return true;
        } catch (RemoteException disconnected) {
            return false;
        }
    }

    static Bundle snapshot(OriginalMvEditorSession.Snapshot snapshot, long rejected) {
        final Bundle data = new Bundle();
        if (snapshot == null) return data;
        data.putBoolean("ready", snapshot.ready());
        data.putBoolean("playing", snapshot.playing());
        data.putDouble("time", snapshot.time());
        data.putDouble("duration", snapshot.duration());
        final boolean rejectionIsNewer = rejected > snapshot.completed();
        data.putLong("request", rejectionIsNewer ? rejected : snapshot.completed());
        data.putInt("result", rejectionIsNewer ? -1 : snapshot.result());
        data.putInt("capabilities", snapshot.editCapabilities());
        data.putInt(QUALITY_MODE, snapshot.qualityMode());
        data.putInt("stageControl", snapshot.stageControl());
        return data;
    }

    static OriginalMvEditorSession.Snapshot readSnapshot(Bundle data) {
        if (!data.containsKey("request")) return null;
        final double time = data.getDouble("time"), duration = data.getDouble("duration");
        if (!Double.isFinite(time) || !Double.isFinite(duration) || time < 0 || duration < 0) return null;
        return new OriginalMvEditorSession.Snapshot(time, duration, data.getLong("request"),
                data.getBoolean("ready"), data.getBoolean("playing"), data.getInt("result"),
                data.getInt("capabilities"), data.getInt(QUALITY_MODE), data.getInt("stageControl", -1));
    }

    static void putCameraSnapshot(Bundle data, OriginalMvEditorSession.CameraSnapshot camera, long rejected) {
        if (camera == null) return;
        final Bundle value = new Bundle();
        final boolean rejectionIsNewer = rejected > camera.completedRequestId();
        value.putFloatArray("pose", camera.pose());
        value.putBoolean("active", camera.active());
        value.putLong("request", rejectionIsNewer ? rejected : camera.completedRequestId());
        value.putInt("result", rejectionIsNewer ? -1 : camera.commandResult());
        data.putBundle("camera", value);
    }

    static OriginalMvEditorSession.CameraSnapshot readCameraSnapshot(Bundle data) {
        final Bundle value = data.getBundle("camera");
        if (value == null) return null;
        final float[] pose = value.getFloatArray("pose");
        if (pose == null || pose.length != 8) return null;
        for (float field : pose) if (!Float.isFinite(field)) return null;
        return new OriginalMvEditorSession.CameraSnapshot(pose, value.getLong("request"),
                value.getBoolean("active"), value.getInt("result"));
    }

    static Bundle edits(long request, OriginalMvEditorSession.TimelineEdit[] edits) {
        final int[] types = new int[edits.length * 2];
        final double[] numbers = new double[edits.length * 5];
        for (int i = 0; i < edits.length; i++) {
            final OriginalMvEditorSession.TimelineEdit edit = edits[i];
            types[2 * i] = edit.kind();
            types[2 * i + 1] = edit.track();
            numbers[5 * i] = edit.sourceStart();
            numbers[5 * i + 1] = edit.sourceDuration();
            numbers[5 * i + 2] = edit.start();
            numbers[5 * i + 3] = edit.duration();
            numbers[5 * i + 4] = edit.value();
        }
        final Bundle data = new Bundle();
        data.putLong("request", request);
        data.putIntArray("types", types);
        data.putDoubleArray("numbers", numbers);
        return data;
    }

    static OriginalMvEditorSession.TimelineEdit[] readEdits(Bundle data) {
        final int[] types = data.getIntArray("types");
        final double[] numbers = data.getDoubleArray("numbers");
        if (types == null || numbers == null || types.length % 2 != 0 || types.length > 2 * EDIT_LIMIT ||
                numbers.length != (types.length / 2) * 5) return null;
        for (double value : numbers) if (!Double.isFinite(value)) return null;
        final OriginalMvEditorSession.TimelineEdit[] edits = new OriginalMvEditorSession.TimelineEdit[types.length / 2];
        for (int i = 0; i < edits.length; i++) {
            final int kind = types[2 * i], track = types[2 * i + 1];
            if (kind < 1 || kind > MAX_EDIT_KIND || track < 1 || track > 2) return null;
            edits[i] = new OriginalMvEditorSession.TimelineEdit(kind, track,
                    numbers[5 * i], numbers[5 * i + 1], numbers[5 * i + 2], numbers[5 * i + 3], numbers[5 * i + 4]);
        }
        return edits;
    }
}
