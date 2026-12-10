package com.tagundo.elichika

import android.content.Context
import android.content.res.Configuration
import android.view.ContextThemeWrapper
import android.widget.FrameLayout
import kotlin.math.roundToInt

internal enum class AppUiSize(val label: Int, val scale: Float) {
    SMALL(R.string.ui_size_small, 0.8f),
    SLIGHTLY_SMALL(R.string.ui_size_slightly_small, 0.87f),
    NORMAL(R.string.ui_size_normal, 0.94f),
    SLIGHTLY_LARGE(R.string.ui_size_slightly_large, 1f),
    LARGE(R.string.ui_size_large, 1.1f);

    fun save(context: Context) {
        context.getSharedPreferences("elichika", Context.MODE_PRIVATE).edit().putString(KEY, name).apply()
    }

    // App dialogs have their own window, outside the activity's scaled viewport.
    fun dialogContext(context: Context): Context {
        if (scale == 1f) return context
        val density = (context.resources.configuration.densityDpi * scale).roundToInt()
        return ContextThemeWrapper(context, R.style.Theme_Elichika).apply {
            applyOverrideConfiguration(Configuration().apply { densityDpi = density })
        }
    }

    companion object {
        private const val KEY = "ui_size"

        fun load(context: Context): AppUiSize {
            val saved = context.getSharedPreferences("elichika", Context.MODE_PRIVATE).getString(KEY, null)
            return entries.firstOrNull { it.name == saved } ?: SLIGHTLY_LARGE
        }
    }
}

/** Keep the native views and live WebViews attached while changing their layout viewport. */
internal class AppUiViewport(context: Context, initialSize: AppUiSize) : FrameLayout(context) {
    var uiSize: AppUiSize = initialSize
        set(value) {
            if (field == value) return
            field = value
            requestLayout()
        }

    override fun onMeasure(widthMeasureSpec: Int, heightMeasureSpec: Int) {
        val width = MeasureSpec.getSize(widthMeasureSpec)
        val height = MeasureSpec.getSize(heightMeasureSpec)
        val scale = uiSize.scale
        getChildAt(0)?.measure(
            MeasureSpec.makeMeasureSpec((width / scale).roundToInt(), MeasureSpec.EXACTLY),
            MeasureSpec.makeMeasureSpec((height / scale).roundToInt(), MeasureSpec.EXACTLY),
        )
        setMeasuredDimension(width, height)
    }

    override fun onLayout(changed: Boolean, left: Int, top: Int, right: Int, bottom: Int) {
        val content = getChildAt(0) ?: return
        content.layout(0, 0, content.measuredWidth, content.measuredHeight)
        content.pivotX = 0f
        content.pivotY = 0f
        content.scaleX = uiSize.scale
        content.scaleY = uiSize.scale
    }
}
