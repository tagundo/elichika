package com.klab.lovelive.allstars.fovmod;

import android.app.Activity;

/** Focus compatibility for the pinned Unity runtime hosted by Elichika. */
public final class FovMod {
    private FovMod() {}

    public static boolean canResumeVisibleUnityWithoutFocus(Activity owner) {
        // The published implementation only opts its own game activities into this path.
        return false;
    }
}
