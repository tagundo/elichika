package com.unity3d.player;

import android.content.Context;
import android.content.res.Configuration;
import android.view.Surface;
import android.widget.FrameLayout;
import java.util.ArrayList;
import java.util.List;

/** Test-only shape of the public Unity Android APIs used by the host. */
public class UnityPlayer extends FrameLayout {
    public static final List<String> calls = new ArrayList<>();
    public static boolean failConstruction;

    public UnityPlayer(Context context) {
        super(context);
        calls.add("construct");
        if (failConstruction) throw new UnsatisfiedLinkError("test fixture");
    }

    public void resume() { calls.add("resume"); }
    public void pause() { calls.add("pause"); }
    public void windowFocusChanged(boolean focused) { calls.add("focus:" + focused); }
    public void configurationChanged(Configuration config) { calls.add("config"); }
    public void lowMemory() { calls.add("memory"); }

    public boolean displayChanged(int display, Surface surface) {
        if (display != 0) throw new AssertionError("Unexpected display");
        calls.add(surface == null ? "surface:restore" : "surface:set");
        return true;
    }

    public void destroy() { throw new AssertionError("Legacy destroy may terminate the host process"); }
}
