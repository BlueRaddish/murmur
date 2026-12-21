package io.github.blueraddish.murmurmic;

import android.graphics.*;
import android.graphics.drawable.Drawable;

/** Decorative backlight for the centered readout. Shares the meter's frame clock. */
final class Spotlight extends Drawable {
    private final Paint paint=new Paint(Paint.ANTI_ALIAS_FLAG);
    private final float density;
    private Shader wash;
    private int color,alpha=255;
    private float light,pulse;

    Spotlight(float density) { this.density=density; }

    void update(int tint,float intensity,float rings) {
        if(color==tint && light==intensity && pulse==rings) return;
        if(color!=tint) {
            color=tint;
            wash=new RadialGradient(0,0,1,new int[]{color,(color&0xffffff)|0x84000000,color&0xffffff},
                    new float[]{0,.48f,1},Shader.TileMode.CLAMP);
        }
        light=intensity;
        pulse=rings;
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
        if(pulse>0 && radius>=130*density) {
            paint.setShader(null);
            paint.setStyle(Paint.Style.STROKE);
            paint.setStrokeWidth(density*.8f/radius);
            paint.setColor(color);
            paint.setAlpha(Math.round(alpha*(.056f+.105f*pulse)));
            canvas.drawCircle(0,0,.57f+.09f*pulse,paint);
            paint.setAlpha(Math.round(alpha*(.032f+.065f*pulse)));
            canvas.drawCircle(0,0,.72f+.115f*pulse,paint);
        }
        canvas.restore();
    }
    @Override public void setAlpha(int value) { alpha=value; invalidateSelf(); }
    @Override public int getAlpha() { return alpha; }
    @Override public void setColorFilter(ColorFilter value) { paint.setColorFilter(value); invalidateSelf(); }
    @Override public int getOpacity() { return PixelFormat.TRANSLUCENT; }
}
