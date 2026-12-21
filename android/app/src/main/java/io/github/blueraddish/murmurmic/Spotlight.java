package io.github.blueraddish.murmurmic;

import android.graphics.*;
import android.graphics.drawable.Drawable;

/** Decorative backlight for the centered readout. Shares the meter's frame clock. */
final class Spotlight extends Drawable {
    private final Paint paint=new Paint(Paint.ANTI_ALIAS_FLAG);
    private final float density;
    private Shader wash;
    private int color,alpha=255;
    private float light;

    Spotlight(float density) { this.density=density; }

    void update(int tint,float intensity) {
        if(color==tint && light==intensity) return;
        if(color!=tint) {
            color=tint;
            wash=new RadialGradient(0,0,1,new int[]{color,(color&0xffffff)|0x84000000,color&0xffffff},
                    new float[]{0,.48f,1},Shader.TileMode.CLAMP);
        }
        light=intensity;
        invalidateSelf();
    }

    @Override public void draw(Canvas canvas) {
        if(light<=0 || wash==null) return;
        Rect bounds=getBounds();
        float radius=Math.min(220*density,Math.min(bounds.width()*.5f,bounds.height()*.49f));
        if(radius<=0) return;
        canvas.save();
        canvas.translate(bounds.exactCenterX(),bounds.exactCenterY());
        canvas.scale(radius,radius);
        paint.setStyle(Paint.Style.FILL);
        paint.setShader(wash);
        paint.setAlpha(Math.round(alpha*light));
        canvas.drawCircle(0,0,1,paint);
        canvas.restore();
    }
    @Override public void setAlpha(int value) { alpha=value; invalidateSelf(); }
    @Override public int getAlpha() { return alpha; }
    @Override public void setColorFilter(ColorFilter value) { paint.setColorFilter(value); invalidateSelf(); }
    @Override public int getOpacity() { return PixelFormat.TRANSLUCENT; }
}
