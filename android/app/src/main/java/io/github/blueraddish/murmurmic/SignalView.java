package io.github.blueraddish.murmurmic;

import android.animation.ValueAnimator;
import android.content.Context;
import android.graphics.*;
import android.os.SystemClock;
import android.view.View;
import java.util.Arrays;

/** Bottom-edge audio trace. Height always grows upwards from the same baseline. */
final class SignalView extends View {
    static final int SAMPLE_MS = 50;
    private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final float density;
    private float[] history = new float[0], resting = new float[0];
    private boolean live, smooth;
    private float step, reach, baseline;
    private int navigationInset;

    void setNavigationInset(int inset) {
        if (navigationInset == inset) return;
        navigationInset = inset;
        if (getHeight()>0) palette();
        invalidate();
    }
    private long lastSample;
    private Shader[] haze;
    private Shader bars;

    SignalView(Context context) {
        super(context);
        density = getResources().getDisplayMetrics().density;
        setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_NO);
    }

    @Override protected void onSizeChanged(int w,int h,int oldW,int oldH) {
        if (w==0 || h==0) return;
        int count = Math.max(36,Math.min(180,Math.round(w/(5.4f*density))));
        step = (float)w/count;
        history = new float[count+2];
        resting = new float[history.length];
        // A quiet, stationary contour while the mic is off. Never generate live peaks.
        for (int i=0;i<resting.length;i++) {
            double x=(double)i/count;
            double envelope=.5+.24*Math.cos(13*x-2.8)+.16*Math.sin(24*x)+.1*Math.cos(46*x);
            resting[i]=(float)(.07 + envelope*(.16 + .15*Math.pow(Math.cos(46*x),2)));
        }
        palette();
    }

    private RadialGradient bloom(float x,float y,float radius,int color) {
        return new RadialGradient(x,y,radius,color,color&0x00ffffff,Shader.TileMode.CLAMP);
    }

    private void palette() {
        // Leave the glow edge to edge, but keep quiet syllables above Android's buttons.
        baseline = getHeight()-navigationInset;
        reach = Math.max(1,getHeight()*.49f-navigationInset);
        haze = new Shader[]{
            bloom(.38f,1.06f,.98f,live?0x66cc4953:0x45277d71),
            bloom(.90f,1.06f,.68f,live?0x658a376c:0x4a246782),
            bloom(.17f,1.12f,.58f,live?0x80ee8b4d:0x5445b98f)
        };
        int[] colors = live ? new int[]{0xffffbd84,0xffff8e80,0xffff7297,0xffea95c9}
                            : new int[]{0xff72dbcc,0xff95efb4,0xff7bddd2,0xff70b0e8};
        Shader horizontal = new LinearGradient(0,0,Math.max(1,getWidth()),0,colors,null,Shader.TileMode.CLAMP);
        Shader vertical = new LinearGradient(0,baseline,0,baseline-reach,
            new int[]{0x48ffffff,0xbaffffff,0xffffffff},new float[]{0,.35f,.85f},Shader.TileMode.CLAMP);
        bars = new ComposeShader(vertical,horizontal,PorterDuff.Mode.SRC_IN);
    }

    void sample(boolean recording,float level) {
        if (!live && !recording) return;
        if (recording!=live) {
            live=recording;
            Arrays.fill(history,0);
            palette();
        }
        if (live && history.length>1) {
            // Logarithmic scale keeps both normal speech and quiet handsets readable.
            float measured=(float)Math.max(0,Math.min(1,(20*Math.log10(Math.max(1e-5f,level))+66)/52));
            System.arraycopy(history,1,history,0,history.length-1);
            history[history.length-1]=measured;
            lastSample=SystemClock.uptimeMillis();
            smooth=ValueAnimator.areAnimatorsEnabled();
        }
        invalidate();
    }

    @Override protected void onDraw(Canvas canvas) {
        if (haze==null) return;
        paint.setAlpha(255);
        canvas.save();
        canvas.scale(getWidth(),getHeight());
        for (Shader gradient:haze) {
            paint.setShader(gradient);
            canvas.drawRect(0,0,1,1,paint);
        }
        canvas.restore();
        float shift=1;
        if (live && smooth) {
            shift=Math.min(1,(SystemClock.uptimeMillis()-lastSample)/(float)SAMPLE_MS);
            if (shift<1) postInvalidateOnAnimation();
        }
        paint.setShader(bars);
        paint.setAlpha(live?255:205);
        float half=step*.275f, bottom=baseline;
        for (int i=0;i<history.length;i++) {
            float x=(i-.5f-(live?shift:0))*step;
            float magnitude=live?history[i]:resting[i];
            float top=bottom-2*density-magnitude*reach;
            canvas.drawRoundRect(x-half,top,x+half,bottom+half,half,half,paint);
        }
    }
}
