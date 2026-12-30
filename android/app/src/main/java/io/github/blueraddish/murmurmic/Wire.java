package io.github.blueraddish.murmurmic;

import org.json.JSONObject;
import java.io.*;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.nio.ShortBuffer;
import java.nio.charset.StandardCharsets;
import java.util.UUID;

final class Wire {
    static final UUID SERVICE = UUID.fromString("c8a8b041-48ae-45bf-bd8b-7fd5e0e045f1");
    static final int CONTROL=1, PCM=2, MAX=65536;
    final DataInputStream input;
    final DataOutputStream output;
    Wire(InputStream in,OutputStream out) { input=new DataInputStream(in); output=new DataOutputStream(out); }
    static final class Frame {
        final int kind; final byte[] data;
        Frame(int kind,byte[] data) { this.kind=kind; this.data=data; }
    }
    Frame read() throws IOException {
        int length=input.readInt();
        if(length<1 || length>MAX) throw new IOException("Invalid message length");
        int kind=input.readUnsignedByte();
        if(kind!=CONTROL && kind!=PCM) throw new IOException("Unknown message type");
        byte[] data=new byte[length-1]; input.readFully(data);
        return new Frame(kind,data);
    }
    synchronized void send(int kind,byte[] data) throws IOException {
        if(data.length+1>MAX) throw new IOException("Message too large");
        output.writeInt(data.length+1); output.writeByte(kind); output.write(data); output.flush();
    }
    static final class Pcm {
        static final int PREFIX=1+16;
        final ByteBuffer frame;
        final ShortBuffer samples;
        Pcm(UUID id,int capacity) {
            if(capacity<1 || capacity>(MAX-PREFIX)/2) throw new IllegalArgumentException("Invalid PCM capacity");
            frame=ByteBuffer.allocate(4+PREFIX+2*capacity);
            frame.position(4);
            frame.put((byte)PCM).putLong(id.getMostSignificantBits()).putLong(id.getLeastSignificantBits());
            samples=frame.duplicate().order(ByteOrder.LITTLE_ENDIAN).asShortBuffer();
        }
    }
    synchronized void audio(Pcm packet,short[] source,int count) throws IOException {
        if(count<1 || count>packet.samples.capacity() || count>source.length)
            throw new IOException("Invalid PCM length");
        int length=Pcm.PREFIX+2*count;
        packet.frame.putInt(0,length);
        packet.samples.position(0);
        packet.samples.put(source,0,count);
        output.write(packet.frame.array(),0,4+length);
        output.flush();
    }
    void command(String op,Object... values) throws Exception {
        JSONObject message=new JSONObject(); message.put("op",op);
        for(int i=0;i<values.length;i+=2) message.put((String)values[i],values[i+1]);
        send(CONTROL,message.toString().getBytes(StandardCharsets.UTF_8));
    }
}
