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
    final Spotlight spotlight;
    private float[] heights=new float[0], speeds=new float[0], resting=new float[0];
    private boolean live,busy,lightMode;
    void setLight(boolean light) {
        if(lightMode==light) return;
        lightMode=light;
        palette();
    }
    private final FinishMotion finish=new FinishMotion();
    private int leftColor,rightColor,buttonColor;
    private long lastCompletion;
    private boolean wasConnected;
    private final Glow envelope=new Glow();
    private float lastGlow=65, lastLight=.09f;
    private android.graphics.drawable.GradientDrawable button;
    void setButton(android.graphics.drawable.GradientDrawable background) {
        button=background;
        invalidate();
    }
    private float step,reach,baseline;
    private int navigationInset;
    private long lastFrame;
    private PhonePalette colors=PhonePalette.DEFAULT;
    private Shader hazeLeft,hazeRight,bars;

    SignalView(Context context) {
        super(context);
        density=getResources().getDisplayMetrics().density;
        spotlight=new Spotlight(density);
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
        gradients(colors.record,colors.busy);
        invalidate();
    }

    private void gradients(int a,int b) {
        leftColor=a; rightColor=b; buttonColor=PhonePalette.readable(a);
        hazeLeft=new RadialGradient(.21f,1f,.86f,a,a&0xffffff,Shader.TileMode.CLAMP);
        hazeRight=new RadialGradient(.88f,1.06f,.78f,b,b&0xffffff,Shader.TileMode.CLAMP);
        if(lightMode) {
            if(Color.luminance(a)>.26f) a=blend(a,PhonePalette.darkInk(a),.62f);
            if(Color.luminance(b)>.26f) b=blend(b,PhonePalette.darkInk(b),.62f);
        } else {
            if(Color.luminance(a)<.14f) a=PhonePalette.readable(a);
            if(Color.luminance(b)<.14f) b=PhonePalette.readable(b);
        }
        Shader tint=new LinearGradient(0,0,getWidth(),0,a,b,Shader.TileMode.CLAMP);
        Shader mask=new LinearGradient(0,baseline,0,baseline-reach,
                new int[]{0x70ffffff,0xfaffffff,0xffffffff},new float[]{0,.32f,1},Shader.TileMode.CLAMP);
        bars=new ComposeShader(mask,tint,PorterDuff.Mode.SRC_IN);
    }
    private static int blend(int a,int b,float t) {
        float s=1-t;
        return Color.rgb(Math.round(Color.red(a)*s+Color.red(b)*t),
                         Math.round(Color.green(a)*s+Color.green(b)*t),
                         Math.round(Color.blue(a)*s+Color.blue(b)*t));
    }
    void sample(boolean recording,boolean transcribing,PhonePalette incoming,long completed,boolean connected) {
        finish.update(SystemClock.elapsedRealtime(),recording,transcribing,completed,connected);
        if(busy!=transcribing || colors!=incoming || live!=recording || wasConnected!=connected || lastCompletion!=completed) {
            wasConnected=connected; lastCompletion=completed;
            busy=transcribing; colors=incoming;
            if(recording && !live) {
                envelope.reset();
                lastFrame=0;
                Arrays.fill(heights,0); Arrays.fill(speeds,0);
            }
            live=recording;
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
        boolean animate=ValueAnimator.areAnimatorsEnabled();
        boolean settling=finish.frame(SystemClock.elapsedRealtime(),animate,busy);
        int a=blend(blend(colors.record,colors.busy,finish.amber),0xff8ee2b9,finish.mint);
        int b=blend(blend(colors.busy,Color.WHITE,finish.amber),0xff62dab6,finish.mint);
        if(a!=leftColor || b!=rightColor) gradients(a,b);
        if(button!=null && (button.getColor()==null ||
                button.getColor().getDefaultColor()!=buttonColor))
            button.setColor(buttonColor);
        float peak=live?advance(animate):0;
        if(live) {
            float energy=animate?envelope.follow(peak,lastFrame):0;
            lastGlow=65+40*energy;
            lastLight=.10f+.055f*energy;
        }
        float glow=65+26*finish.amber+38*finish.mint;
        float restingLight=.09f+.025f*finish.amber+.045f*finish.mint;
        float light=live?lastLight:lastLight+(restingLight-lastLight)*finish.settle;
        spotlight.update(buttonColor,colors.haze?light:0);
        if(colors.haze) {
            float intensity=live?lastGlow:lastGlow+(glow-lastGlow)*finish.settle;
            paint.setAlpha(Math.round(intensity*(lightMode?.55f:1)));
            canvas.save();
            canvas.scale(getWidth(),getHeight());
            paint.setShader(hazeLeft); canvas.drawRect(0,0,1,1,paint);
            paint.setShader(hazeRight); canvas.drawRect(0,0,1,1,paint);
            canvas.restore();
        }
        paint.setShader(bars);
        paint.setAlpha(live?255:Math.round(205+50*Math.max(1-finish.settle,finish.amber+finish.mint)));
        float half=step*.30f;
        for(int i=0;i<heights.length;i++) {
            float x=(i+.5f)*step;
            float height=live?heights[i]:heights[i]+(resting[i]-heights[i])*finish.settle;
            float top=baseline-2*density-height*reach;
            canvas.drawRoundRect(x-half,top,x+half,baseline+half,half,half,paint);
        }
        if((live || settling) && isShown()) {
            if(animate) postInvalidateOnAnimation();
            else postInvalidateDelayed(220);
        }
    }
}