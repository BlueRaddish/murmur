package io.github.blueraddish.murmurmic;

/** A take can complete between two UI ticks. Keep the confirmation separate from idle. */
final class FinishMotion {
    static final int BLEND=240, CONFIRM=180, EXIT=650;
    private long stop=-1, processing=-1, success=-1, returning=-1, seen;
    private float fromBusy;
    private boolean live;
    float settle=1, amber, mint;

    private static float smooth(long elapsed,int duration) {
        float x=Math.max(0,Math.min(1,elapsed/(float)duration));
        return x*x*(3-2*x);
    }

    void update(long now,boolean recording,boolean busy,long completed,boolean connected) {
        if(recording || !connected) {
            stop=processing=success=returning=-1;
            amber=mint=0; settle=1; seen=completed; live=recording;
            return;
        }
        if(live) { stop=now; live=false; }
        boolean confirmed=completed!=0 && completed!=seen && now-completed<EXIT+CONFIRM;
        seen=completed;
        if((busy || confirmed) && processing<0 && success<0) {
            processing=now;
            returning=-1;
        }
        if(confirmed) success=Math.max(now,processing+BLEND);
        if(!busy && success<0 && processing>=0) {
            returning=now; fromBusy=amber; processing=-1;
        }
    }

    boolean frame(long now,boolean animate,boolean busy) {
        if(!animate) {
            amber=busy?1:0; mint=0; settle=1;
            stop=processing=success=returning=-1;
            return false;
        }
        settle=stop<0?1:smooth(now-stop,EXIT);
        amber=processing<0?0:smooth(now-processing,BLEND);
        mint=0;
        if(success>=0 && now>=success) {
            long elapsed=now-success;
            mint=elapsed<CONFIRM?smooth(elapsed,CONFIRM):1-smooth(elapsed-CONFIRM,EXIT);
            amber=1-smooth(elapsed,CONFIRM);
            if(elapsed>=CONFIRM+EXIT) success=processing=-1;
        } else if(returning>=0) {
            amber=fromBusy*(1-smooth(now-returning,EXIT));
            if(now-returning>=EXIT) returning=-1;
        }
        return settle<1 || success>=0 || returning>=0 || (processing>=0 && amber<1);
    }
}
