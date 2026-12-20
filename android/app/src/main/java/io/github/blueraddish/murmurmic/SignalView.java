package io.github.blueraddish.murmurmic;

import android.content.Context;
import android.graphics.*;
import android.view.View;

/** Idle illustration becomes a history of measured microphone levels during capture. */
final class SignalView extends View {
    private final Paint brush = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final float[] history = new float[14];
    private static final int[] IDLE = {6,14,28,45,23,12,33,56,31,18,8,16,7,4};
    private boolean live;
    private final int accent, danger;
    SignalView(Context context) {
        super(context);
        accent = context.getColor(R.color.accent);
        danger = context.getColor(R.color.stop);
        brush.setStrokeCap(Paint.Cap.ROUND);
        setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_NO);
    }
    void sample(boolean recording, float level) {
        if (!live && !recording) return;
        live = recording;
        if (live) {
            System.arraycopy(history,0,history,1,history.length-1);
            history[0] = Math.min(1f,(float)Math.sqrt(level*12));
        } else java.util.Arrays.fill(history,0);
        invalidate();
    }
    @Override protected void onDraw(Canvas c) {
        float scale = Math.min(getWidth()/344f,getHeight()/206f);
        c.translate(getWidth()/2f,getHeight()/2f);
        c.scale(scale,scale);
        int color = live ? danger : accent;
        brush.setStyle(Paint.Style.FILL);
        brush.setColor(color);
        for(int r : new int[]{100,80,62}) {
            brush.setAlpha(r==100?10:r==80?17:25);
            c.drawCircle(0,0,r,brush);
        }
        brush.setStyle(Paint.Style.STROKE);
        brush.setStrokeWidth(4);
        for(int i=0;i<history.length;i++) {
            float height = live ? 1+history[i]*37 : IDLE[i]/2f;
            brush.setAlpha(230-i*12);
            float x = 60+i*8;
            c.drawLine(x,-height,x,height,brush);
            c.drawLine(-x,-height,-x,height,brush);
        }
        brush.setStyle(Paint.Style.FILL);
        brush.setColor(color);
        c.drawCircle(0,0,47,brush);
        brush.setColor(getContext().getColor(R.color.onAccent));
        if (live) {
            c.drawRoundRect(-14,-14,14,14,5,5,brush);
        } else {
            brush.setStyle(Paint.Style.STROKE);
            brush.setStrokeWidth(3.5f);
            c.drawRoundRect(-8,-20,8,6,8,8,brush);
            c.drawArc(-15,-16,15,14,0,180,false,brush);
            c.drawLine(0,14,0,21,brush);
            c.drawLine(-7,21,7,21,brush);
        }
    }
}
