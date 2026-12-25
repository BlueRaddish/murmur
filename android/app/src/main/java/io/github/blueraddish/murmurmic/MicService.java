package io.github.blueraddish.murmurmic;

import android.app.*;
import android.bluetooth.*;
import android.content.*;
import android.content.pm.ServiceInfo;
import android.media.*;
import android.os.*;
import org.json.JSONObject;
import java.nio.*;
import java.nio.charset.StandardCharsets;
import java.util.UUID;
import java.util.concurrent.*;

public class MicService extends Service {
    private static final UUID LAB_SERVICE=UUID.fromString("c8a8b041-48ae-45bf-bd8b-7fd5e0e045f2");
    private static final String APP_NAME=BuildConfig.LAB?"Murmur Lab":"Murmur Mic";
    static volatile MicService instance;
    static volatile String status="Bluetooth link is off";
    static volatile boolean linked=false,recording=false,transcribing=false;
    static volatile boolean historyShared,canPaste,canEnter,canContinuous;
    static volatile boolean continuous; // The active take's mode is confirmed by the PC.
    static volatile boolean enterPending;
    static volatile long enterResult; // elapsed time, negative for a refused tap
    static volatile long completedAt;
    static volatile PhonePalette palette=PhonePalette.DEFAULT;
    static volatile float[] spectrum;
    static volatile long startedAt;
    static volatile String problem="";
    final Object gate=new Object();
    final ExecutorService actions=Executors.newSingleThreadExecutor();
    final ScheduledExecutorService watchdog=Executors.newSingleThreadScheduledExecutor();
    volatile boolean running;
    volatile BluetoothServerSocket server;
    volatile BluetoothSocket peer;
    volatile Wire wire;
    volatile long lastPc;
    volatile Listening applied;
    volatile boolean syncFailed;
    volatile int syncPending;
    volatile AudioRecord audio;
    volatile String takeId;
    volatile Thread captureThread;
    String allowedPc;
    private String enterId;
    private String libraryRequest;
    private JSONObject libraryReply;

    @Override public void onCreate() {
        super.onCreate(); instance=this;
        NotificationManager manager=getSystemService(NotificationManager.class);
        manager.createNotificationChannel(new NotificationChannel("link","Phone microphone",NotificationManager.IMPORTANCE_LOW));
    }
    @Override public int onStartCommand(Intent intent,int flags,int startId) {
        String action=intent==null?"":intent.getAction();
        if("off".equals(action)) { problem=""; stopSelf(); return START_NOT_STICKY; }
        if("stop".equals(action)) { if(running) request(false); else stopSelf(); return START_NOT_STICKY; }
        if(!running) {
            allowedPc=intent==null?null:intent.getStringExtra("pc");
            if(allowedPc==null || !BluetoothAdapter.checkBluetoothAddress(allowedPc)) { stopSelf(); return START_NOT_STICKY; }
            int types=ServiceInfo.FOREGROUND_SERVICE_TYPE_CONNECTED_DEVICE;
            if(Build.VERSION.SDK_INT>=30) types|=ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE;
            startForeground(31,notification("Waiting for PC"),types);
            running=true; problem="";
            new Thread(this::serve,"murmur-bluetooth").start();
            watchdog.scheduleAtFixedRate(()->{
                if(peer!=null && SystemClock.elapsedRealtime()-lastPc>15000) disconnect("PC stopped responding; microphone stopped");
            },3,3,TimeUnit.SECONDS);
        }
        return START_NOT_STICKY;
    }
    Notification notification(String text) {
        PendingIntent open=PendingIntent.getActivity(this,0,new Intent(this,MainActivity.class),PendingIntent.FLAG_IMMUTABLE|PendingIntent.FLAG_UPDATE_CURRENT);
        PendingIntent off=PendingIntent.getService(this,1,new Intent(this,MicService.class).setAction("off"),PendingIntent.FLAG_IMMUTABLE|PendingIntent.FLAG_UPDATE_CURRENT);
        Notification.Builder builder=new Notification.Builder(this,"link").setSmallIcon(R.drawable.murmur_mark).setContentTitle(APP_NAME).setContentText(text).setContentIntent(open).setOngoing(true).addAction(new Notification.Action.Builder(null,"Disconnect",off).build());
        if(recording) {
            PendingIntent stop=PendingIntent.getService(this,2,new Intent(this,MicService.class).setAction("stop"),PendingIntent.FLAG_IMMUTABLE|PendingIntent.FLAG_UPDATE_CURRENT);
            builder.addAction(new Notification.Action.Builder(null,"Stop recording",stop).build());
        }
        return builder.build();
    }
    void update(String text) {
        status=text;
        if(running) getSystemService(NotificationManager.class).notify(31,notification(text));
    }
    void serve() {
        try {
            BluetoothAdapter adapter=getSystemService(BluetoothManager.class).getAdapter();
            if(adapter==null || !adapter.isEnabled()) throw new Exception("Turn Bluetooth on, then enable the link again");
            server=adapter.listenUsingRfcommWithServiceRecord(APP_NAME,BuildConfig.LAB?LAB_SERVICE:Wire.SERVICE);
            while(running) {
                update("Ready — connect from Murmur on your PC");
                BluetoothSocket socket=server.accept();
                BluetoothDevice remote=socket.getRemoteDevice();
                if(!allowedPc.equalsIgnoreCase(remote.getAddress()) || remote.getBondState()!=BluetoothDevice.BOND_BONDED) { socket.close(); continue; }
                peer=socket;
                try {
                    Wire channel=new Wire(socket.getInputStream(),socket.getOutputStream()); wire=channel;
                    lastPc=SystemClock.elapsedRealtime();
                    channel.command("hello","version",1,"rate",16000,"format","s16le-mono",
                            "lab",BuildConfig.LAB,"listening",true);
                    Wire.Frame hello=channel.read();
                    if(hello.kind!=Wire.CONTROL) throw new Exception("Invalid PC handshake");
                    JSONObject response=new JSONObject(new String(hello.data,StandardCharsets.UTF_8));
                    if(!"hello_ack".equals(response.optString("op")) || response.optInt("version")!=1) throw new Exception("Update the Murmur desktop companion");
                    canEnter=response.optBoolean("enter");
                    canContinuous=canEnter && response.optBoolean("continuous");
                    enterResult=0;
                    enterPending=false;
                    historyShared=response.optBoolean("history",BuildConfig.LAB);
                    canPaste=historyShared && response.optBoolean("paste");
                    palette=PhonePalette.read(response,PhonePalette.DEFAULT);
                    transcribing=false; completedAt=0; problem="";
                    openListening(channel,response,Listening.preferences(this));
                    update("Connected — phone microphone is off");
                    while(running && peer==socket) {
                        Wire.Frame frame=channel.read();
                        if(frame.kind!=Wire.CONTROL) throw new Exception("Unexpected PC audio packet");
                        JSONObject message=new JSONObject(new String(frame.data,StandardCharsets.UTF_8));
                        lastPc=SystemClock.elapsedRealtime();
                        String op=message.getString("op");
                        palette=PhonePalette.read(message,palette);
                        if("ping".equals(op)) channel.command("pong");
                        else if("listening_ack".equals(op)) receiveListening(channel,message);
                        else if("enter_result".equals(op) && canEnter) receiveEnter(message);
                        else if(historyShared && "library".equals(op)) receiveLibrary(channel,message);
                        else if("start".equals(op)) startCapture(channel,message.getString("id"),canContinuous && message.optBoolean("continuous"));
                        else if("stop".equals(op)) {
                            if(message.optString("id").equals(takeId)) stopCapture();
                        } else if("state".equals(op)) {
                            String state=message.optString("state");
                            // Desktop can signal busy before stop, and idle immediately after complete.
                            transcribing="busy".equals(state);
                            if("error".equals(state)) completedAt=0;
                            if("error".equals(state)) { problem=message.optString("message","PC could not start recording"); update(problem); }
                            else if(!recording) update("select_phone".equals(state)?"Select the phone microphone in Murmur on your PC":"busy".equals(state)?"Transcribing on PC…":"Connected — phone microphone is off");
                        } else if("complete".equals(op)) {
                            if(!recording && problem.isEmpty()) {
                                transcribing=false;
                                completedAt=SystemClock.elapsedRealtime();
                                update("Transcribed on PC — ready for another take");
                            }
                        }
                        else throw new Exception("Unknown PC command");
                    }
                } catch(Exception error) {
                    if(running) { problem=recording?"Connection lost. Recording cancelled. Reconnect from your PC.":"Link closed. Reconnect from Murmur on your PC."; }
                } finally {
                    synchronized(gate) {
                        linked=false; wire=null; applied=null; syncPending=0; syncFailed=false;
                    }
                    historyShared=canPaste=canEnter=canContinuous=enterPending=false; clearLibrary(); stopCapture();
                    Thread finishing=captureThread;
                    if(finishing!=null) try { finishing.join(2000); } catch(InterruptedException ignored) { Thread.currentThread().interrupt(); }
                    try { socket.close(); } catch(Exception ignored) {}
                    if(peer==socket) peer=null;
                }
            }
        } catch(Exception error) {
            if(running) { problem=error.getMessage()==null?"Bluetooth unavailable":error.getMessage(); update(problem); }
            stopSelf();
        }
    }
    void openListening(Wire channel,JSONObject hello,SharedPreferences prefs) {
        synchronized(gate) {
            if(!running || channel!=wire) return;
            applied=Listening.parse(hello.optJSONObject("listening"));
            syncFailed=false;
            syncPending=0;
            linked=true;
            syncListening(prefs);
        }
    }

    void syncListening(SharedPreferences prefs) {
        synchronized(gate) {
            Wire channel=wire;
            if(!running || !linked || channel==null || applied==null || recording || transcribing) return;
            Listening choice=applied.withOverrides(prefs);
            syncPending++;
            try {
                // The same queue carries Record so an edit cannot arrive after its take.
                actions.execute(()->{
                    if(channel!=wire || !running || !linked) return;
                    try { channel.command("listening","settings",choice.json()); }
                    catch(Exception e) {
                        if(channel==wire) try { channel.input.close(); } catch(Exception ignored) {}
                    }
                });
            } catch(RejectedExecutionException stopped) { syncFailed=true; syncPending--; }
        }
    }

    void receiveListening(Wire channel,JSONObject ack) {
        synchronized(gate) {
            if(!linked || channel!=wire || syncPending==0) return;
            Listening current=Listening.parse(ack.optJSONObject("settings"));
            if(current!=null) applied=current;
            syncFailed=current==null || !Boolean.TRUE.equals(ack.opt("ok"));
            syncPending--;
        }
    }

    // A single pending query, scoped to the authenticated socket. Never keep a
    // reference to the Activity or hand a response to a replacement connection.
    static Wire libraryLink() {
        MicService s=instance;
        return historyShared && s!=null && s.running && linked?s.wire:null;
    }
    synchronized boolean queryLibrary(Wire channel,String request,String action,int offset,String id) {
        if(channel==null || channel!=libraryLink() || recording || instance!=this) return false;
        libraryRequest=request;
        libraryReply=null;
        try {
            actions.execute(()->{
                synchronized(this) {
                    if(!request.equals(libraryRequest) || channel!=libraryLink()) return;
                }
                try {
                    if("list".equals(action))
                        channel.command("library","request",request,"action",action,"offset",offset);
                    else if("detail".equals(action))
                        channel.command("library","request",request,"action",action,"id",id,"offset",offset);
                    else channel.command("library","request",request,"action",action,"id",id);
                } catch(Exception e) {
                    // Only close the failed socket, even if another link has since opened.
                    if(channel==wire) try { channel.input.close(); } catch(Exception ignored) {}
                }
            });
            return true;
        } catch(RejectedExecutionException e) { clearLibrary(); return false; }
    }
    synchronized void receiveLibrary(Wire channel,JSONObject reply) {
        if(channel==libraryLink() && libraryRequest!=null && libraryRequest.equals(reply.optString("request")))
            libraryReply=reply;
    }
    synchronized JSONObject pollLibrary(Wire channel,String request) {
        if(channel!=libraryLink() || !request.equals(libraryRequest) || libraryReply==null) return null;
        JSONObject reply=libraryReply;
        clearLibrary();
        return reply;
    }
    synchronized void cancelLibrary(String request) {
        if(request!=null && request.equals(libraryRequest)) clearLibrary();
    }
    private synchronized void clearLibrary() { libraryRequest=null; libraryReply=null; }

    void receiveEnter(JSONObject message) {
        synchronized(gate) {
            if(!enterPending || !java.util.Objects.equals(enterId,message.optString("id",null))) return;
            enterResult=SystemClock.elapsedRealtime()*(message.optBoolean("ok")?1:-1);
            enterPending=false;
        }
    }
    void requestEnter() {
        final Wire channel;
        final String id;
        synchronized(gate) {
            channel=wire;
            id=recording?takeId:null;
            if(channel==null || !running || !linked || !canEnter || enterPending || transcribing) return;
            if(recording && (!continuous || id==null)) return;
            enterId=id;
            enterResult=0;
            enterPending=true;
        }
        try {
            actions.execute(()->{
                if(channel!=wire || !linked || !running) return;
                // A live tap belongs to this take, even if Stop overtakes the worker.
                try {
                    if(id!=null) channel.command("request_enter","id",id);
                    else channel.command("request_enter");
                }
                catch(Exception e) {
                    if(channel==wire) try { channel.input.close(); } catch(Exception ignored) {}
                }
            });
        } catch(RejectedExecutionException e) { enterPending=false; }
    }

    public void request(boolean start) { request(start,false); }
    void request(boolean start,boolean useContinuous) {
        Wire channel=wire;
        if(!running || !linked || channel==null || actions.isShutdown()) return;
        try { actions.execute(()->{
            if(!linked || channel!=wire) return;
            try {
                if(start && canContinuous) channel.command("request_start","continuous",useContinuous);
                else channel.command(start?"request_start":"request_stop");
            } catch(Exception error) {
                if(channel==wire) disconnect("Bluetooth interrupted; microphone stopped");
            }
        }); } catch(RejectedExecutionException ignored) { /* Link was disabled during the tap. */ }
    }
    void startCapture(Wire channel,String id,boolean useContinuous) throws Exception {
        UUID.fromString(id);
        synchronized(gate) {
            if(captureThread!=null && captureThread.isAlive()) { channel.command("error","id",id,"message","Previous recording is still stopping"); return; }
            continuous=useContinuous;
            transcribing=false; completedAt=0; takeId=id; problem=""; startedAt=SystemClock.elapsedRealtime(); recording=true;
            captureThread=new Thread(()->capture(channel,id,useContinuous),"murmur-microphone"); captureThread.start();
        }
    }
    void capture(Wire channel,String id,boolean useContinuous) {
        AudioRecord recorder=null;
        PowerManager.WakeLock wake=getSystemService(PowerManager.class).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK,"MurmurMic:recording");
        try {
            // Renew only while audio is flowing. A stalled capture still times out.
            wake.setReferenceCounted(false);
            wake.acquire(31*60*1000L);
            long renewAt=SystemClock.elapsedRealtime()+30*60*1000L;
            int min=AudioRecord.getMinBufferSize(16000,AudioFormat.CHANNEL_IN_MONO,AudioFormat.ENCODING_PCM_16BIT);
            if(min<=0) throw new Exception("This phone cannot record 16 kHz audio");
            recorder=new AudioRecord.Builder().setAudioSource(MediaRecorder.AudioSource.MIC).setAudioFormat(new AudioFormat.Builder().setEncoding(AudioFormat.ENCODING_PCM_16BIT).setSampleRate(16000).setChannelMask(AudioFormat.CHANNEL_IN_MONO).build()).setBufferSizeInBytes(Math.max(min*2,6400)).build();
            AudioDeviceInfo builtin=null;
            for(AudioDeviceInfo device:getSystemService(AudioManager.class).getDevices(AudioManager.GET_DEVICES_INPUTS)) if(device.getType()==AudioDeviceInfo.TYPE_BUILTIN_MIC) { builtin=device; break; }
            if(builtin==null || !recorder.setPreferredDevice(builtin)) throw new Exception("Phone built-in microphone is unavailable");
            synchronized(gate) {
                if(!recording || wire!=channel || !id.equals(takeId)) return;
                audio=recorder; recorder.startRecording();
            }
            channel.command("started","id",id); update("Recording — tap Stop when finished");
            VoiceBands meter=new VoiceBands();
            short[] samples=new short[VoiceBands.SIZE];
            UUID token=UUID.fromString(id);
            long total=0;
            while(recording && wire==channel && id.equals(takeId)) {
                int read=recorder.read(samples,0,samples.length,AudioRecord.READ_BLOCKING);
                if(read<0) { if(!recording) break; throw new Exception("Microphone read failed: "+read); }
                if(read==0) continue;
                AudioDeviceInfo routed=recorder.getRoutedDevice();
                if(routed!=null && routed.getType()!=AudioDeviceInfo.TYPE_BUILTIN_MIC) throw new Exception("Microphone route changed; recording stopped");
                total+=read;
                if(!useContinuous && total>16000L*1800) throw new Exception("30-minute take limit reached");
                if(useContinuous && SystemClock.elapsedRealtime()>=renewAt) {
                    wake.acquire(31*60*1000L);
                    renewAt=SystemClock.elapsedRealtime()+30*60*1000L;
                }
                ByteBuffer packet=ByteBuffer.allocate(16+read*2).order(ByteOrder.BIG_ENDIAN);
                packet.putLong(token.getMostSignificantBits()).putLong(token.getLeastSignificantBits());
                packet.order(ByteOrder.LITTLE_ENDIAN);
                packet.asShortBuffer().put(samples,0,read);
                channel.send(Wire.PCM,packet.array());
                spectrum=meter.measure(samples,read);
            }
        } catch(Exception error) {
            problem=error.getMessage()==null?"Microphone failed":error.getMessage();
            try { channel.command("error","id",id,"message",problem); } catch(Exception ignored) {}
        } finally {
            synchronized(gate) {
                if(recorder!=null) { try { recorder.stop(); } catch(Exception ignored) {} recorder.release(); }
                if(audio==recorder) audio=null;
                recording=false; continuous=false; spectrum=null;
                if(id.equals(enterId)) enterPending=false;
            }
            if(wake.isHeld()) wake.release();
            if(linked) update(transcribing?"Transcribing on PC…":"Connected — phone microphone is off");
            try { channel.command("ended","id",id); } catch(Exception ignored) {}
        }
    }
    void stopCapture() {
        synchronized(gate) {
            recording=false;
            AudioRecord recorder=audio;
            if(recorder!=null) try { recorder.stop(); } catch(Exception ignored) {}
        }
    }
    void disconnect(String reason) {
        problem=reason; linked=false; clearLibrary(); stopCapture();
        BluetoothSocket socket=peer;
        if(socket!=null) try { socket.close(); } catch(Exception ignored) {}
    }
    @Override public void onDestroy() {
        running=false; disconnect(problem); wire=null;
        try { if(server!=null) server.close(); } catch(Exception ignored) {}
        watchdog.shutdownNow(); actions.shutdownNow();
        instance=null; status="Bluetooth link is off";
        super.onDestroy();
    }
    @Override public IBinder onBind(Intent intent) { return null; }
}
