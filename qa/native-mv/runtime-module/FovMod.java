package com.klab.lovelive.allstars.fovmod;

import android.app.Activity;
import android.os.Looper;
import android.util.Log;

import java.lang.ref.WeakReference;
import java.util.function.BooleanSupplier;

/** Focus compatibility for the pinned Unity runtime hosted by Elichika. */
public final class FovMod {
    private static WeakReference<Activity> inlineOwner = new WeakReference<>(null);
    private static WeakReference<BooleanSupplier> inlineVisible = new WeakReference<>(null);

    private static boolean mvDiffusionResolved;
    private static boolean mvDiffusionLoaded;

    private FovMod() {}

    private static native int nativeBindOriginalMvDiffusion();

    /** Called on UnityMain only in the original MV worker. */
    public static void bindOriginalMvDiffusion() {
        if (mvDiffusionResolved) return;
        try {
            if (!mvDiffusionLoaded) {
                System.loadLibrary("fovmod");
                mvDiffusionLoaded = true;
            }
            int result = nativeBindOriginalMvDiffusion();
            if (result == 0) return; // Unity has not mapped both engine images yet.
            mvDiffusionResolved = true;
            if (result > 0) Log.i("ElichikaNativeMV", "MV_EDITOR original diffusion camera binder ready");
            else Log.w("ElichikaNativeMV", "MV_EDITOR original diffusion camera ABI unavailable");
        } catch (LinkageError | SecurityException unavailable) {
            mvDiffusionResolved = true;
            Log.w("ElichikaNativeMV", "MV_EDITOR original diffusion helper unavailable");
        }
    }

    public static void setInlinePreview(Activity owner, BooleanSupplier visible) {
        if (Looper.myLooper() != Looper.getMainLooper() || owner == null) return;
        final String activity = owner.getClass().getName();
        if (!"com.tagundo.elichika.MainActivity".equals(activity) &&
                !"com.tagundo.elichika.mv.OriginalMvWorkerActivity".equals(activity)) return;
        if (visible == null && owner != inlineOwner.get()) return;
        inlineOwner = new WeakReference<>(visible == null ? null : owner);
        inlineVisible = new WeakReference<>(visible);
    }

    public static boolean canResumeVisibleUnityWithoutFocus(Activity owner) {
        if (Looper.myLooper() != Looper.getMainLooper() || owner == null || owner != inlineOwner.get()) return false;
        final BooleanSupplier visible = inlineVisible.get();
        final boolean allowed = visible != null && !owner.isFinishing() && !owner.isDestroyed() &&
                visible.getAsBoolean();
        Log.i("ElichikaNativeMV", "MV_EDITOR FOCUSLESS_RESUME allowed=" + allowed);
        return allowed;
    }
}
