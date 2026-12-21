package io.github.blueraddish.murmurmic;

public final class FinishMotionCheck {
    static void require(boolean ok) { if(!ok) throw new AssertionError(); }
    public static void main(String[] args) {
        FinishMotion m=new FinishMotion();
        m.update(10,true,false,0,true);
        m.update(100,false,true,0,true);
        require(m.frame(220,true,true) && m.amber==.5f && m.settle<.5f);
        require(!m.frame(750,true,true) && m.amber==1 && m.settle==1);
        m.update(800,false,false,780,true);
        require(m.frame(980,true,false) && m.mint==1 && m.amber==0);
        require(m.frame(1305,true,false) && m.mint==.5f);
        m.update(1700,false,false,780,true);
        require(!m.frame(1700,true,false) && m.mint==0 && m.amber==0);
        // A fast take can finish before the first idle render.
        m.update(2000,true,false,0,true);
        m.update(2100,false,false,2090,true);
        require(m.frame(2340,true,false) && m.amber==1 && m.mint==0);
        require(m.frame(2520,true,false) && m.mint==1);
        m.update(2530,true,false,0,true);
        require(!m.frame(2530,true,false) && m.mint==0);
        m.update(2600,false,true,0,true);
        m.frame(2860,true,true);
        m.update(2870,false,false,0,true);
        require(m.frame(3100,true,false) && m.mint==0 && m.amber<1);
        m.update(3200,false,false,3190,true);
        require(!m.frame(3200,false,false) && m.mint==0 && m.settle==1);
        m.update(3300,false,false,3290,false);
        require(!m.frame(3350,true,false) && m.mint==0);
        System.out.println("Passed stop, busy, confirmation, idle, interruption and reduced motion");
    }
}
