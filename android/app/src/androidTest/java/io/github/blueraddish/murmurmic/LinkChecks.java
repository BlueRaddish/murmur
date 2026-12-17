package io.github.blueraddish.murmurmic;

import android.app.*;
import android.bluetooth.*;
import android.content.*;
import android.content.pm.ServiceInfo;
import android.os.*;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.util.UUID;
import org.json.JSONObject;

/** Actual foreground-service/audio lifecycle on an owned emulator; Bluetooth is not simulated as passing. */
public class LinkChecks extends Instrumentation {
    @Override public void onCreate(Bundle args) { super.onCreate(args); start(); }
    void require(boolean condition,String message) { if(!condition) throw new AssertionError(message); }
    interface Condition { boolean check(); }
    void await(Condition condition,String message) throws Exception {
        long deadline=SystemClock.elapsedRealtime()+8000;
        while(!condition.check() && SystemClock.elapsedRealtime()<deadline) Thread.sleep(25);
        require(condition.check(),message);
    }
    @Override public void onStart() {
        Bundle result=new Bundle();
        Context context=getTargetContext();
        try {
            require(Build.FINGERPRINT.startsWith("google/sdk_gphone") || Build.PRODUCT.startsWith("sdk_gphone"),"This check is restricted to the owned emulator");
            startActivitySync(new Intent(context,MainActivity.class).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
            BluetoothAdapter adapter=context.getSystemService(BluetoothManager.class).getAdapter();
            require(adapter!=null && adapter.isEnabled(),"Enable the emulator Bluetooth adapter first");
            context.stopService(new Intent(context,MicService.class));
            await(()->MicService.instance==null,"Old verification service did not stop");
            context.startForegroundService(new Intent(context,MicService.class).putExtra("pc","12:34:56:78:9A:BC"));
            await(()->MicService.instance!=null && MicService.instance.server!=null,"Secure RFCOMM listener did not start: "+MicService.problem);
            MicService service=MicService.instance;
            require(!MicService.recording && service.audio==null,"Waiting link unexpectedly opened the microphone");
            require((service.getForegroundServiceType() & ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE)!=0,"Missing actual microphone foreground-service type");
            result.putBoolean("foreground_service_and_secure_listener",true);

            // Exercise AudioRecord and the actual Java wire encoder locally. This
            // does not establish a radio connection or use the host microphone.
            ByteArrayOutputStream bytes=new ByteArrayOutputStream();
            Wire fixture=new Wire(new ByteArrayInputStream(new byte[0]),bytes);
            service.wire=fixture;
            String id=UUID.randomUUID().toString();
            service.startCapture(fixture,id);
            await(()->service.audio!=null && bytes.size()>650 || !MicService.problem.isEmpty(),"Emulated microphone produced no audio frames");
            require(MicService.problem.isEmpty(),MicService.problem);
            service.stopCapture(); service.captureThread.join(3000);
            require(!service.captureThread.isAlive() && service.audio==null && !MicService.recording,"Audio capture did not stop/release");
            Wire decoder=new Wire(new ByteArrayInputStream(bytes.toByteArray()),new ByteArrayOutputStream());
            boolean started=false,ended=false; int samples=0;
            while(decoder.input.available()>0) {
                Wire.Frame frame=decoder.read();
                if(frame.kind==Wire.CONTROL) {
                    JSONObject message=new JSONObject(new String(frame.data,StandardCharsets.UTF_8));
                    require(id.equals(message.getString("id")),"Wrong recording identity");
                    if("started".equals(message.getString("op"))) started=true;
                    if("ended".equals(message.getString("op"))) ended=true;
                    require(!"error".equals(message.getString("op")),message.toString());
                } else {
                    require(frame.data.length>=18 && (frame.data.length-16)%2==0,"Malformed PCM from actual recorder");
                    samples+=(frame.data.length-16)/2;
                }
            }
            require(started && ended && samples>0,"Missing start/audio/end frames");
            result.putInt("emulated_microphone_samples",samples);
            result.putBoolean("actual_audio_record_stop_release",true);
            context.stopService(new Intent(context,MicService.class));
            await(()->MicService.instance==null,"Foreground service did not stop");
            service.request(false); // late UI tap must be harmless after shutdown
            context.startService(new Intent(context,MicService.class).setAction("stop"));
            Thread.sleep(200);
            await(()->MicService.instance==null,"Old notification recreated an idle service");
            result.putBoolean("stop_and_late_tap_cleanup",true);
            result.putBoolean("physical_bluetooth_or_phone",false);
            result.putBoolean("passed",true);
            finish(Activity.RESULT_OK,result);
        } catch(Throwable error) {
            result.putString("error",error.toString());
            result.putBoolean("passed",false);
            finish(Activity.RESULT_CANCELED,result);
        } finally {
            context.stopService(new Intent(context,MicService.class));
        }
    }
}
