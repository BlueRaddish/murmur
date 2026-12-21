package io.github.blueraddish.murmurmic;

import android.animation.ValueAnimator;
import android.content.Context;
import android.graphics.*;
import android.os.SystemClock;
import android.view.View;
import java.util.Arrays;

/** One fixed column per frequency position. Input energy moves the tips vertically. */
final class SignalView extends View {
    static final int SAMPLE_MS=50;
    private final Paint paint=new Paint(Paint.ANTI_ALIAS_FLAG);
    private final float density;
    private float[] heights=new float[0], speeds=new float[0], resting=new float[0];
    private boolean live,busy;
    private float step,reach,baseline;
    private int navigationInset;
    private long lastFrame;
    private PhonePalette colors=PhonePalette.DEFAULT;
    private Shader hazeLeft,hazeRight,bars;

    SignalView(Context context) {
        super(context);
        density=getResources().getDisplayMetrics().density;
        setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_NO);
    }
    void setNavigationInset(int inset) {
        if(navigationInset==inset) return;
        navigationInset=inset;
        palette();
    }
    @Override protected void onSizeChanged(int w,int h,int oldW,int oldH) {
        if(w==0 || h==0) return;
        int count=Math.max(36,Math.min(120,Math.round(w/(6*density))));
        step=(float)w/count;
        heights=new float[count]; speeds=new float[count]; resting=new float[count];
        for(int i=0;i<count;i++) {
            double x=(double)i/count;
            double envelope=.5+.24*Math.cos(13*x-2.8)+.16*Math.sin(24*x)+.1*Math.cos(46*x);
            resting[i]=(float)(.07+envelope*(.16+.15*Math.pow(Math.cos(46*x),2)));
        }
        palette();
    }

    private void palette() {
        if(getHeight()==0 || getWidth()==0) return;
        baseline=getHeight()-navigationInset;
        reach=Math.max(1,getHeight()*.49f-navigationInset);
        int a=busy?colors.busy:colors.record, b=busy?Color.WHITE:colors.busy;
        hazeLeft=new RadialGradient(.21f,1f,.86f,a,a&0xffffff,Shader.TileMode.CLAMP);
        hazeRight=new RadialGradient(.88f,1.06f,.78f,b,b&0xffffff,Shader.TileMode.CLAMP);
        // Preserve the two PC hues. Lift unusually dark choices just enough to read.
        if(Color.luminance(a)<.14f) a=PhonePalette.readable(a);
        if(Color.luminance(b)<.14f) b=PhonePalette.readable(b);
        Shader tint=new LinearGradient(0,0,getWidth(),0,a,b,Shader.TileMode.CLAMP);
        Shader mask=new LinearGradient(0,baseline,0,baseline-reach,
                new int[]{0x70ffffff,0xfaffffff,0xffffffff},new float[]{0,.32f,1},Shader.TileMode.CLAMP);
        bars=new ComposeShader(mask,tint,PorterDuff.Mode.SRC_IN);
        invalidate();
    }
    void sample(boolean recording,boolean transcribing,PhonePalette incoming) {
        if(busy!=transcribing || colors!=incoming) {
            busy=transcribing; colors=incoming; palette();
        }
        if(live!=recording) {
            live=recording;
            lastFrame=0;
            Arrays.fill(heights,0); Arrays.fill(speeds,0);
            invalidate();
        }
    }

    private float advance(boolean animate) {
        long now=SystemClock.uptimeMillis();
        float dt=lastFrame==0?.016f:Math.min(.04f,(now-lastFrame)*.001f);
        lastFrame=now;
        float[] bins=MicService.spectrum;
        float peak=0;
        for(int i=0;i<heights.length;i++) {
            float target=bins==null?0:VoiceBands.height(bins,i,heights.length);
            if(animate) {
                // Underdamped attack gives each syllable a small kick. Substeps
                // keep the spring stable on slower displays and after dropped frames.
                float k=target>heights[i]?48f:25f;
                for(float left=dt;left>0;left-=.006f) {
                    float h=Math.min(left,.006f);
                    speeds[i]+=h*(k*k*(target-heights[i])-1.44f*k*speeds[i]);
                    heights[i]+=speeds[i]*h;
                }
                heights[i]=Math.max(0,Math.min(1,heights[i]));
            } else {
                heights[i]=target; speeds[i]=0;
            }
            peak=Math.max(peak,heights[i]);
        }
        return peak;
    }

    @Override protected void onDraw(Canvas canvas) {
        if(bars==null) return;
        boolean animate=live && ValueAnimator.areAnimatorsEnabled();
        float peak=live?advance(animate):0;
        if(colors.haze) {
            paint.setAlpha(animate?(int)(52+78*peak):65);
            canvas.save();
            canvas.scale(getWidth(),getHeight());
            paint.setShader(hazeLeft); canvas.drawRect(0,0,1,1,paint);
            paint.setShader(hazeRight); canvas.drawRect(0,0,1,1,paint);
            canvas.restore();
        }
        paint.setShader(bars);
        paint.setAlpha(live?255:205);
        float half=step*.30f;
        for(int i=0;i<heights.length;i++) {
            float x=(i+.5f)*step;
            float top=baseline-2*density-(live?heights[i]:resting[i])*reach;
            canvas.drawRoundRect(x-half,top,x+half,baseline+half,half,half,paint);
        }
        if(live && isShown()) {
            if(animate) postInvalidateOnAnimation();
            else postInvalidateDelayed(220);
        }
    }
}