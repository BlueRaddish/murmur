package io.github.blueraddish.murmurmic;

import android.app.*;
import android.bluetooth.*;
import android.content.*;
import android.content.pm.ServiceInfo;
import android.os.*;
import android.view.MotionEvent;
import android.view.View;
import java.util.ArrayList;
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
    private JSONObject outgoing(Wire channel,ByteArrayOutputStream bytes) throws Exception {
        await(()->bytes.size()>0,"Expected a phone command");
        synchronized(channel) {
            Wire decoder=new Wire(new ByteArrayInputStream(bytes.toByteArray()),new ByteArrayOutputStream());
            Wire.Frame frame=decoder.read();
            require(frame.kind==Wire.CONTROL && decoder.input.available()==0,"Unexpected extra command");
            bytes.reset();
            return new JSONObject(new String(frame.data,StandardCharsets.UTF_8));
        }
    }

    private void tap(Activity activity,String text) throws Exception {
        int[] point=new int[2];
        runOnMainSync(()->{
            ArrayList<View> matches=new ArrayList<>();
            activity.getWindow().getDecorView().findViewsWithText(matches,text,
                    View.FIND_VIEWS_WITH_TEXT|View.FIND_VIEWS_WITH_CONTENT_DESCRIPTION);
            if(matches.size()!=1) return;
            View v=matches.get(0);
            v.getLocationOnScreen(point);
            point[0]+=v.getWidth()/2; point[1]+=v.getHeight()/2;
        });
        require(point[0]>0 && point[1]>0,"Missing target: "+text);
        long down=SystemClock.uptimeMillis();
        for(int action:new int[]{MotionEvent.ACTION_DOWN,MotionEvent.ACTION_UP}) {
            MotionEvent event=MotionEvent.obtain(down,SystemClock.uptimeMillis(),action,point[0],point[1],0);
            try { sendPointerSync(event); } finally { event.recycle(); }
        }
        waitForIdleSync();
    }

    private void historyEnter(MicService service,Wire channel,ByteArrayOutputStream bytes) throws Exception {
        MicService.linked=MicService.historyShared=MicService.canPaste=MicService.canEnter=true;
        Activity history=startActivitySync(new Intent(getTargetContext(),HistoryActivity.class)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
        try {
            JSONObject list=outgoing(channel,bytes);
            require("list".equals(list.getString("action")),"Missing history request");
            list.put("items",new org.json.JSONArray().put(new JSONObject().put("id","sample").put("text","Test note")));
            service.receiveLibrary(channel,list);
            Thread.sleep(350);
            int[] clearance=new int[1];
            runOnMainSync(()->{
                View decor=history.getWindow().getDecorView();
                ArrayList<View> keys=new ArrayList<>();
                decor.findViewsWithText(keys,"Enter on PC",View.FIND_VIEWS_WITH_CONTENT_DESCRIPTION);
                if(keys.size()!=1) return;
                View key=keys.get(0);
                int[] position=new int[2];
                key.getLocationInWindow(position);
                android.view.WindowInsets insets=decor.getRootWindowInsets();
                int nav=Build.VERSION.SDK_INT>=30
                        ?insets.getInsetsIgnoringVisibility(android.view.WindowInsets.Type.navigationBars()).bottom
                        :insets.getStableInsetBottom();
                clearance[0]=decor.getHeight()-nav-position[1]-key.getHeight();
            });
            require(clearance[0]>=Math.round(28*history.getResources().getDisplayMetrics().density),
                    "History Enter too close to navigation bar, clearance in px = "+clearance[0]);
            Bundle geometry=new Bundle();
            geometry.putInt("history_enter_clearance_px",clearance[0]);
            sendStatus(1,geometry);
            for(boolean success:new boolean[]{false,true}) {
                tap(history,"Test note");
                tap(history,"Enter on PC");
                JSONObject paste=outgoing(channel,bytes);
                require("paste".equals(paste.getString("action")),"Enter overtook the paste");
                Thread.sleep(150);
                require(bytes.size()==0,"Unconfirmed paste generated a key");
                service.receiveLibrary(channel,paste.put("pasted",success));
                if(success) {
                    require("request_enter".equals(outgoing(channel,bytes).getString("op")),"Missing Enter");
                    tap(history,"Enter on PC"); // Already waiting for the PC's key acknowledgement.
                }
                Thread.sleep(300);
                require(bytes.size()==0,"Unexpected duplicate or failed-paste Enter");
            }
        } finally {
            MicService.linked=MicService.historyShared=MicService.canPaste=MicService.canEnter=false;
            MicService.enterPending=false;
            runOnMainSync(history::finish);
        }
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
            service.startCapture(fixture,id,false);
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
            bytes.reset();
            historyEnter(service,fixture,bytes);
            result.putBoolean("history_enter_after_confirmed_paste",true);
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
