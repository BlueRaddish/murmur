package io.github.blueraddish.murmurmic;

import android.animation.ArgbEvaluator;
import android.animation.ValueAnimator;
import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.view.Gravity;
import android.view.View;
import android.view.animation.PathInterpolator;
import android.widget.Button;
import android.widget.FrameLayout;
import android.widget.ImageButton;

/** Normal takes merge the actions. Continuous takes keep two independent targets. */
final class RecorderRow extends FrameLayout {
    private final Paint paint=new Paint(Paint.ANTI_ALIAS_FLAG);
    private final ArgbEvaluator tint=new ArgbEvaluator();
    private final Button record;
    private final ImageButton enter;
    private final int diameter, gap, padding;
    private int panel, accent=PhonePalette.DEFAULT.record;
    private boolean paired, merged;
    private float progress;
    private ValueAnimator motion;

    RecorderRow(Context context,Button record,ImageButton enter,int diameter,int gap) {
        super(context);
        this.record=record;
        this.enter=enter;
        this.diameter=diameter;
        this.gap=gap;
        padding=record.getPaddingEnd();
        setWillNotDraw(false);
        addView(enter,new LayoutParams(diameter,diameter,Gravity.END));
        addView(record,new LayoutParams(LayoutParams.MATCH_PARENT,diameter));
        frame(1);
    }

    void setColor(int value) {
        if(accent==value) return;
        accent=value;
        invalidate();
    }

    void update(boolean connected,boolean merge,int paper) {
        panel=paper;
        invalidate();
        if(connected==paired && merge==merged) return;
        boolean animate=connected && paired && isLaidOut() && ValueAnimator.areAnimatorsEnabled();
        paired=connected;
        merged=merge;
        if(motion!=null) motion.cancel();
        LayoutParams params=(LayoutParams)record.getLayoutParams();
        params.setMarginEnd(paired && !merged?diameter+gap:0);
        record.setLayoutParams(params);
        enter.setImportantForAccessibility(paired && !merged?IMPORTANT_FOR_ACCESSIBILITY_AUTO:
                IMPORTANT_FOR_ACCESSIBILITY_NO_HIDE_DESCENDANTS);
        float target=paired && !merged?0:1;
        if(!animate || progress==target) {
            frame(target);
            return;
        }
        motion=ValueAnimator.ofFloat(progress,target);
        motion.setDuration(Math.round(380*Math.abs(target-progress)));
        motion.setInterpolator(new PathInterpolator(.42f,0,.2f,1));
        motion.addUpdateListener(a->frame((float)a.getAnimatedValue()));
        motion.start();
    }

    private void frame(float value) {
        progress=value;
        enter.setVisibility(value==1?View.INVISIBLE:View.VISIBLE);
        enter.setImageAlpha(Math.round(255*Math.max(0,1-value*3)));
        // Keep the label over the moving pill, clear of the disappearing arrow.
        int extra=Math.round((diameter+gap)*((paired && !merged?0:1)-value));
        record.setPaddingRelative(padding+Math.max(0,-extra),record.getPaddingTop(),
                padding+Math.max(0,extra),record.getPaddingBottom());
        enter.setTranslationX((getLayoutDirection()==View.LAYOUT_DIRECTION_RTL?1:-1)*shift());
        invalidate();
    }

    private float shift() { return diameter*.58f*progress; }

    @Override protected void onDraw(Canvas canvas) {
        float r=diameter*.5f;
        boolean rtl=getLayoutDirection()==View.LAYOUT_DIRECTION_RTL;
        int save=canvas.save();
        if(rtl) canvas.scale(-1,1,getWidth()*.5f,r);
        if(progress<1) {
            paint.setColor((int)tint.evaluate(Math.min(1,progress*2),panel,accent));
            canvas.drawCircle(getWidth()-r-shift(),r,r,paint);
        }
        paint.setColor(accent);
        canvas.drawRoundRect(0,0,getWidth()-(diameter+gap)*(1-progress),diameter,r,r,paint);
        canvas.restoreToCount(save);
    }
}
