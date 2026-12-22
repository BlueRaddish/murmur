package io.github.blueraddish.murmurmic;

import android.animation.ValueAnimator;
import android.content.Context;
import android.content.res.ColorStateList;
import android.graphics.*;
import android.graphics.drawable.Drawable;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.RippleDrawable;
import android.view.View;

/** Drawn behind the native controls. The connecting glass never extends their hit areas. */
final class GlassControls extends Drawable {
    private final View primary, secondary;
    private final float edge;
    private final Paint paint=new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Path body=new Path(), bridge=new Path();
    private final RectF first=new RectF(), second=new RectF();
    private Shader glass, rim, fill;
    private RecorderTheme theme;
    private int color, alpha=255;
    private boolean live;
    private float join;
    private ValueAnimator motion;

    GlassControls(Context context,View primary,View secondary) {
        this.primary=primary;
        this.secondary=secondary;
        edge=Math.max(1f,context.getResources().getDisplayMetrics().density);
        // The children can change size even when the row keeps its bounds.
        if(primary!=null) {
            View.OnLayoutChangeListener layout=(v,l,t,r,b,ol,ot,or,ob)->{
                glass=fill=null;
                invalidateSelf();
            };
            primary.addOnLayoutChangeListener(layout);
            secondary.addOnLayoutChangeListener(layout);
        }
    }

    static RippleDrawable header(Context context,RecorderTheme theme,int hue) {
        GlassControls lens=new GlassControls(context,null,null);
        lens.update(theme,hue,false);
        GradientDrawable mask=new GradientDrawable();
        mask.setShape(GradientDrawable.OVAL);
        mask.setColor(Color.WHITE);
        return new RippleDrawable(ColorStateList.valueOf((theme.ink&0xffffff)|0x30000000),lens,mask);
    }

    void update(RecorderTheme colors,int hue,boolean recording) {
        boolean initial=theme==null;
        if(theme!=colors) {
            theme=colors;
            glass=fill=null;
            invalidateSelf();
        }
        setColor(PhonePalette.readable(hue));
        if(live==recording) return;
        live=recording;
        if(motion!=null) motion.cancel();
        float target=recording?1:0;
        if(initial || !ValueAnimator.areAnimatorsEnabled()) {
            join=target;
            invalidateSelf();
            return;
        }
        motion=ValueAnimator.ofFloat(join,target);
        motion.setDuration(recording?280:190);
        motion.addUpdateListener(a->{
            join=(float)a.getAnimatedValue();
            invalidateSelf();
        });
        motion.start();
    }

    // SignalView supplies the same contrast-adjusted colour as its completion animation.
    void setColor(int readableColor) {
        if(color==readableColor) return;
        color=readableColor;
        fill=null;
        invalidateSelf();
    }

    private void surfaces(float top,float bottom) {
        boolean light=theme.light;
        glass=new LinearGradient(0,top,0,bottom,
                new int[]{0x8cffffff,0x32ffffff,0x0bffffff,0x00ffffff,0x09051622,0x45ffffff},
                new float[]{0,.095f,.33f,.54f,.83f,1},Shader.TileMode.CLAMP);
        rim=new LinearGradient(0,top,0,bottom,
                new int[]{light?0x48273643:0xd0ffffff,light?0x31273643:0x44ffffff,
                        light?0x22273643:0x13ffffff,light?0x44273643:0x62ffffff},
                new float[]{0,.18f,.66f,1},Shader.TileMode.CLAMP);
    }

    private static int tint(int base,int hue,float amount) {
        return Color.argb(238,
                Math.round(Color.red(base)*(1-amount)+Color.red(hue)*amount),
                Math.round(Color.green(base)*(1-amount)+Color.green(hue)*amount),
                Math.round(Color.blue(base)*(1-amount)+Color.blue(hue)*amount));
    }

    private void capsule(RectF bounds) {
        float r=Math.min(bounds.width(),bounds.height())*.5f;
        body.addRoundRect(bounds,r,r,Path.Direction.CW);
    }

    private void connect(RectF left,RectF right) {
        // Each cubic meets the end caps tangentially. At the midpoint the two
        // handles contribute 3/4 of the displacement, fixing the neck width.
        float r=Math.min(left.height(),right.height())*.5f;
        float gap=right.left-left.right;
        if(gap<0 || gap>r || Math.abs(left.centerY()-right.centerY())>r*.25f) return;
        float angle=(float)Math.toRadians(24+21*join);
        float sin=(float)Math.sin(angle), cos=(float)Math.cos(angle);
        float dy=r*sin, handle=(dy-r*.37f*join)*4/3;
        float dx=handle*sin/cos;
        float x=left.right-r*(1-cos), y=left.centerY();
        float u=right.left+r*(1-cos), v=right.centerY();
        bridge.rewind();
        bridge.moveTo(x,y-dy);
        bridge.cubicTo(x+dx,y-dy+handle,u-dx,v-dy+handle,u,v-dy);
        bridge.lineTo(u,v+dy);
        bridge.cubicTo(u-dx,v+dy-handle,x+dx,y+dy-handle,x,y+dy);
        bridge.close();
        // A single outline keeps the rim continuous across both controls.
        body.op(bridge,Path.Op.UNION);
    }

    @Override public void draw(Canvas canvas) {
        if(theme==null || getBounds().isEmpty()) return;
        boolean header=primary==null;
        boolean pair=!header && secondary.getVisibility()==View.VISIBLE && secondary.getWidth()>0;
        float inset=edge*.5f;
        if(header) first.set(getBounds());
        else first.set(primary.getLeft(),primary.getTop(),primary.getRight(),primary.getBottom());
        first.inset(inset,inset);
        if(first.isEmpty()) return;
        if(pair) {
            second.set(secondary.getLeft(),secondary.getTop(),secondary.getRight(),secondary.getBottom());
            second.inset(inset,inset);
            pair=!second.isEmpty();
        }
        body.rewind();
        capsule(first);
        boolean forward=pair && first.left<second.left;
        if(pair) {
            capsule(second);
            if(join>0) connect(forward?first:second,forward?second:first);
        }
        int neutral=tint(theme.paper,color,header?.055f:.13f);
        if(pair && fill==null) {
            float bleed=first.height()*.14f;
            float from=forward?first.right-bleed:first.left+bleed;
            float to=forward?second.left+bleed:second.right-bleed;
            fill=new LinearGradient(from,0,to,0,color,neutral,Shader.TileMode.CLAMP);
        }
        if(glass==null) surfaces(first.top,first.bottom);
        paint.setStyle(Paint.Style.FILL);
        paint.setShader(pair?fill:null);
        paint.setColor(header?neutral:color);
        paint.setAlpha(header?alpha*238/255:alpha);
        canvas.drawPath(body,paint);
        paint.setAlpha(alpha);
        paint.setShader(glass);
        canvas.drawPath(body,paint);
        paint.setStyle(Paint.Style.STROKE);
        paint.setStrokeWidth(edge);
        paint.setShader(rim);
        canvas.drawPath(body,paint);
    }

    @Override protected void onBoundsChange(Rect bounds) { glass=fill=null; }
    @Override public void setAlpha(int value) { alpha=value; invalidateSelf(); }
    @Override public int getAlpha() { return alpha; }
    @Override public void setColorFilter(ColorFilter filter) { paint.setColorFilter(filter); invalidateSelf(); }
    @Override public int getOpacity() { return PixelFormat.TRANSLUCENT; }
}
