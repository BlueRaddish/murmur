package io.github.blueraddish.murmurmic;

import android.app.Activity;
import android.content.Context;
import android.graphics.Color;
import android.os.Build;
import android.view.View;
import android.view.Window;
import android.view.WindowInsetsController;

/** The recorder, device picker and Lab history share a local display preference. */
final class RecorderTheme {
    final boolean light;
    final int canvas,paper,ink,muted,accent,soft,stop,onAccent;

    RecorderTheme(Context c) {
        light=c.getSharedPreferences("display",Context.MODE_PRIVATE).getBoolean("light",false);
        canvas=light?0xfff7f9fa:c.getColor(R.color.canvas);
        paper=light?0xffe7edf0:c.getColor(R.color.paper);
        ink=light?0xff111b20:c.getColor(R.color.ink);
        muted=light?0xff465860:c.getColor(R.color.muted);
        accent=light?0xff116447:c.getColor(R.color.accent);
        soft=light?0xffd8eee4:c.getColor(R.color.soft);
        stop=light?0xffa32829:c.getColor(R.color.stop);
        onAccent=light?Color.WHITE:c.getColor(R.color.onAccent);
    }

    RecorderTheme toggle(Context c) {
        c.getSharedPreferences("display",Context.MODE_PRIVATE).edit().putBoolean("light",!light).apply();
        return new RecorderTheme(c);
    }

    void systemBars(Activity activity) {
        Window w=activity.getWindow();
        w.setStatusBarColor(Color.TRANSPARENT);
        w.setNavigationBarColor(Color.TRANSPARENT);
        w.setNavigationBarContrastEnforced(false);
        if(Build.VERSION.SDK_INT>=30) {
            int mask=WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS |
                     WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS;
            WindowInsetsController controller=w.getInsetsController();
            if(controller!=null) controller.setSystemBarsAppearance(light?mask:0,mask);
        } else {
            View decor=w.getDecorView();
            int mask=View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR|View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR;
            int flags=decor.getSystemUiVisibility();
            decor.setSystemUiVisibility(light?flags|mask:flags&~mask);
        }
    }
}
