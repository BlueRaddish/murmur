package io.github.blueraddish.murmurmic;

import java.util.Arrays;

/** Run with the JDK on a development machine. No Android or microphone required. */
public final class VoiceBandsCheck {
    static float[] tone(VoiceBands meter,double hz,int volume) {
        short[] pcm=new short[320];
        for(int i=0;i<pcm.length;i++) pcm[i]=(short)(volume*Math.sin(2*Math.PI*i*hz/16000));
        short[] copy=pcm.clone();
        float[] result=meter.measure(pcm,pcm.length);
        if(!Arrays.equals(copy,pcm)) throw new AssertionError("PCM changed");
        return result;
    }
    static int peak(float[] bins) {
        int peak=0;
        for(int i=0;i<bins.length;i++) if(bins[i]>bins[peak]) peak=i;
        return peak;
    }
    public static void main(String[] args) {
        VoiceBands meter=new VoiceBands();
        float[] quiet=tone(meter,250,220);
        float[] loud=tone(meter,250,9000);
        if(peak(loud)!=3 || loud[3]<.9 || quiet[3]>.8*loud[3]) throw new AssertionError("Attack");
        float[] repeat=tone(meter,250,9000);
        for(int i=0;i<75;i++)
            if(VoiceBands.height(loud,i,75)!=VoiceBands.height(repeat,i,75))
                throw new AssertionError("Sustained tone drifted");
        float[] high=tone(meter,3000,9000);
        if(peak(high)<26 || high[3]>=loud[3]) throw new AssertionError("Independent bands");
        for(int t=0;t<30;t++) high=tone(meter,0,0);
        for(float h:high) if(!(h>=0 && h<.001)) throw new AssertionError("Silence");
        System.out.println("Passed attack, pitch, fixed columns, silence and PCM preservation");
    }
}
