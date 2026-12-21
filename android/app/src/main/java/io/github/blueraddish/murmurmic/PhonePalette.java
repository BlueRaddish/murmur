package io.github.blueraddish.murmurmic;

import android.graphics.Color;
import org.json.JSONObject;

/** Only accept desktop-supplied RGB colours. Never apply arbitrary UI settings. */
final class PhonePalette {
    static final PhonePalette DEFAULT=new PhonePalette(0xff8ee2b9,0xff7daffb,true);
    final int record,busy;
    final boolean haze;

    private PhonePalette(int a,int b,boolean glow) {
        record=a; busy=b; haze=glow;
    }
    static PhonePalette read(JSONObject packet,PhonePalette fallback) {
        JSONObject palette=packet.optJSONObject("palette");
        if(palette==null) return fallback;
        String a=palette.optString("record"), b=palette.optString("busy");
        if(!a.matches("#[0-9a-fA-F]{6}") || !b.matches("#[0-9a-fA-F]{6}")) return fallback;
        int first=Color.parseColor(a), last=Color.parseColor(b);
        boolean glow=palette.optBoolean("haze",true);
        if(fallback.record==first && fallback.busy==last && fallback.haze==glow) return fallback;
        return new PhonePalette(first,last,glow);
    }
    static int darkInk(int rgb) {
        // Keep labels readable even above a tinted light canvas.
        int c=rgb;
        for(int i=1;Color.luminance(c)>.09f && i<=20;i++) {
            float scale=1-i*.05f;
            c=Color.rgb(Math.round(Color.red(rgb)*scale),Math.round(Color.green(rgb)*scale),
                    Math.round(Color.blue(rgb)*scale));
        }
        return c;
    }
    static int readable(int rgb) {
        // Lift only dark accents against the near-black page and dark button ink.
        int c=rgb;
        for(int i=0;Color.luminance(c)<.34f && i<20;i++) {
            float mix=(i+1)*.05f;
            c=Color.rgb(Math.round(Color.red(rgb)*(1-mix)+255*mix),
                        Math.round(Color.green(rgb)*(1-mix)+255*mix),
                        Math.round(Color.blue(rgb)*(1-mix)+255*mix));
        }
        return c;
    }
}
