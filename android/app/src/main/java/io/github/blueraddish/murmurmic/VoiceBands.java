package io.github.blueraddish.murmurmic;

/** Measures one 20 ms packet at a time. The view receives magnitudes only. */
final class VoiceBands {
    static final int COUNT=40;
    static final int SIZE=320;
    private static final float[] WINDOW=new float[SIZE], COEF=new float[COUNT];
    static {
        for(int i=0;i<SIZE;i++)
            WINDOW[i]=(float)(.5-.5*Math.cos(2*Math.PI*i/(SIZE-1)))/32768f;
        for(int b=0;b<COUNT;b++) {
            // Resolve speech harmonics near the centre and consonants towards the sides.
            double hz=b<16 ? 100+50*b : 850*Math.pow(6200.0/850,(b-15)/24.0);
            COEF[b]=(float)(2*Math.cos(2*Math.PI*hz/16000));
        }
    }
    private final float[] prev=new float[COUNT];
    private float ambient=-66;

    float[] measure(short[] pcm,int n) {
        // Goertzel recurrences on a Hann window. No changes to the outgoing PCM.
        float[] bins=new float[COUNT];
        double energy=0;
        for(int i=0;i<n;i++) energy+=(double)pcm[i]*pcm[i];
        float db=(float)(10*Math.log10(1e-10+energy/(Math.max(n,1)*32768.0*32768)));
        float floor=Math.min(-53,Math.max(-70,db));
        ambient+=(floor-ambient)*(floor<ambient?.07f:.012f);
        float level=clamp((db-ambient-1)/( -23-ambient));
        float strongest=1e-6f;
        for(int b=0;b<COUNT;b++) {
            float a=0,c=0,k=COEF[b];
            for(int i=0;i<n;i++) {
                float next=pcm[i]*WINDOW[i]+k*a-c;
                c=a; a=next;
            }
            bins[b]=(float)Math.sqrt(Math.max(0,a*a+c*c-k*a*c));
            strongest=Math.max(strongest,bins[b]);
        }
        for(int b=0;b<COUNT;b++) {
            // Compress the spectrum separately from loudness so small syllables remain legible.
            float relative=(float)Math.pow(bins[b]/strongest,.34);
            float target=(float)Math.pow(level,.68)*(.09f+.91f*relative);
            bins[b]=prev[b]=Math.max(target,prev[b]*.74f);
        }
        return bins;
    }

    private static float clamp(float x) { return Math.max(0,Math.min(1,x)); }

    // Each column has a stable frequency. Interleave the left and right channels of
    // the display so adjacent harmonics bounce independently even on a mono input.
    static float height(float[] bins,int i,int count) {
        float x=(2*i+1-count)/(float)count;
        float band=Math.max(0,Math.min(COUNT-1,Math.abs(x)*COUNT+(x<0?-.75f:.25f)));
        int a=(int)band;
        float y=bins[a]+(bins[Math.min(COUNT-1,a+1)]-bins[a])*(band-a);
        return y*(1-.17f*x*x);
    }
}
