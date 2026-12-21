package io.github.blueraddish.murmurmic;

/** A quieter envelope for light only. The meter still reads every audio frame. */
final class Glow {
    private float energy;
    private long previous=-1;

    void reset() { energy=0; previous=-1; }

    float follow(float peak,long now) {
        long elapsed=previous<0?16:Math.max(0,Math.min(100,now-previous));
        previous=now;
        double tau=peak>energy?180:350;
        energy+=(peak-energy)*(float)(1-Math.exp(-elapsed/tau));
        return energy;
    }
}
