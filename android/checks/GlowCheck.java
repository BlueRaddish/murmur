package io.github.blueraddish.murmurmic;

public final class GlowCheck {
    static void require(boolean ok) { if(!ok) throw new AssertionError(); }
    public static void main(String[] args) {
        Glow slow=new Glow(),fast=new Glow();
        slow.follow(0,0); fast.follow(0,0);
        float first=fast.follow(1,10);
        require(first>0 && first<.07f);
        float a=0,b=0;
        for(int t=20;t<=180;t+=10) a=fast.follow(1,t);
        for(int t=30;t<=180;t+=30) b=slow.follow(1,t);
        require(Math.abs(a-b)<.001 && a>.62 && a<.65);
        require(fast.follow(0,196)>.94*a);
        for(int t=206;t<=2500;t+=10) b=fast.follow(0,t);
        require(b<.002);
        fast.reset();
        require(fast.follow(0,3000)==0);
        System.out.println("Passed immediate response, gentle attack, slow decay and frame independence");
    }
}
