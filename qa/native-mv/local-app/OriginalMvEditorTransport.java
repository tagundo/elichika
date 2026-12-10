package com.tagundo.elichika.mv;

import android.content.res.Configuration;
import android.util.Log;

import java.util.function.IntConsumer;

interface OriginalMvEditorTransport {
    void prepare(int live, int difficulty, int stage, int asset, int deckType, int qualityMode, boolean resumed,
                 String lineup);
    boolean ready();
    OriginalMvEditorSession.Snapshot snapshot();
    boolean command(int command, long id, double seconds);
    boolean previewEdits(long id, OriginalMvEditorSession.TimelineEdit[] edits);
    OriginalMvEditorSession.CameraSnapshot cameraSnapshot();
    boolean camera(long id, float[] pose);
    void place(int x, int y, int width, int height);
    void hide();
    void resume();
    void pause();
    void setConfiguration(Configuration configuration);
    void onLowMemory();
    void close();

    default void suspendForClose(IntConsumer completed) {
        Log.i("ElichikaNativeMV", "MV_EDITOR PLAYER_PAUSE_BEGIN");
        pause();
        Log.i("ElichikaNativeMV", "MV_EDITOR PLAYER_PAUSE_RETURNED");
        Log.i("ElichikaNativeMV", "MV_EDITOR CLOSE_HIDE_BEGIN");
        hide();
        Log.i("ElichikaNativeMV", "MV_EDITOR CLOSE_HIDE_RETURNED");
        completed.accept(1);
    }
}
