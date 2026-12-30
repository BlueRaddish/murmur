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
    private boolean previews,controlsOnly;
    @Override public void onCreate(Bundle args) {
        super.onCreate(args);
        previews=args!=null && "true".equals(args.getString("previews"));
        controlsOnly=args!=null && "true".equals(args.getString("controls"));
        start();
    }
    private void preview(String name) throws Exception {
        if(!previews) return;
        Thread.sleep(650);
        android.graphics.Bitmap bitmap=getUiAutomation().takeScreenshot();
        try(FileOutputStream file=getTargetContext().openFileOutput(name+".png",Context.MODE_PRIVATE)) {
            require(bitmap.compress(android.graphics.Bitmap.CompressFormat.PNG,100,file),"Screenshot failed");
        } finally { bitmap.recycle(); }
    }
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

    private void checkNoHint(MainActivity screen) {
        require(screen.detail.getVisibility()==View.GONE && screen.detail.length()==0,
                "Connected hint still occupies space");
        require(screen.detail.getCompoundDrawablesRelative()[0]==null,"Unexpected status dot");
    }

    private void listeningSettings(MainActivity screen,MicService service,Wire channel,ByteArrayOutputStream bytes) throws Exception {
        SharedPreferences prefs=screen.getPreferences(0);
        prefs.edit().remove("continuous").remove(Listening.VOICE).remove(Listening.PHRASE).apply();
        String full=new String(new char[80]).replace('\0','a');
        require(Listening.valid(full) && !Listening.valid(full+"a") && !Listening.valid("..."),"Phrase boundaries");
        require(Listening.parse(Listening.DEFAULT.json().put(Listening.VOICE,"true"))==null,"Invalid voice flag accepted");
        prefs.edit().putBoolean(Listening.VOICE,true).apply();
        require(!Listening.DEFAULT.withOverrides(prefs).voice,"Partial preference armed Voice Enter");
        prefs.edit().remove(Listening.VOICE).apply();
        Listening desktop=new Listening(true,false,"violet moon");
        JSONObject hello=new JSONObject().put("listening",desktop.json());
        MicService.canEnter=MicService.canContinuous=true;
        service.openListening(channel,hello,prefs);
        JSONObject first=outgoing(channel,bytes);
        require(first.getString("op").equals("listening") &&
                first.getJSONObject("settings").toString().equals(desktop.json().toString()),"Did not inherit PC settings");
        JSONObject ack=new JSONObject().put("ok",true).put("settings",desktop.json());
        service.receiveListening(channel,ack);
        runOnMainSync(()->{
            screen.render();
            android.view.ViewGroup header=(android.view.ViewGroup)screen.mark.getParent();
            require(screen.mark.getDrawable()!=null && screen.getString(R.string.app_name)
                    .contentEquals(screen.mark.getContentDescription()),"Missing accessible logo");
            for(int i=0;i<header.getChildCount();i++)
                require(!(header.getChildAt(i) instanceof android.widget.TextView),"Unexpected header label");
            require(screen.mark.getRight()<=screen.settings.getLeft() &&
                    screen.themeButton.getRight()<=header.getWidth() &&
                    screen.settings.getLeft()<screen.history.getLeft() &&
                    screen.history.getLeft()<screen.devices.getLeft() &&
                    screen.devices.getLeft()<screen.themeButton.getLeft(),"Unexpected header order");
            require(screen.mode.isChecked(),"Missing PC default in quick switch");
            checkNoHint(screen);
            screen.mode.performClick();
        });
        JSONObject quick=outgoing(channel,bytes).getJSONObject("settings");
        require(!quick.getBoolean(Listening.CONTINUOUS) && quick.getString(Listening.PHRASE).equals(desktop.phrase),
                "Quick control overwrote inherited phrase");
        service.receiveListening(channel,ack.put("settings",quick));
        require(!Listening.preferences(screen).getBoolean("continuous",true),"Existing activity preference lost");
        MicService.linked=false;
        runOnMainSync(()->{
            screen.render();
            screen.settings.performClick();
            ListeningSheet sheet=(ListeningSheet)screen.picker;
            require(!sheet.voice.isChecked() && sheet.phrase.getText().toString().equals("green radish"),"Offline default");
            sheet.continuous.setChecked(true);
            sheet.voice.setChecked(true);
            sheet.phrase.setText("...");
            sheet.save.performClick();
            require(sheet.isShowing() && !sheet.voice.isChecked() && !prefs.contains(Listening.VOICE),"Invalid save armed Voice Enter");
            sheet.phrase.setText("  Green    leaf ");
            sheet.voice.setChecked(true);
            sheet.save.performClick();
        });
        require(prefs.getBoolean(Listening.VOICE,false) && "Green leaf".equals(prefs.getString(Listening.PHRASE,"")),"Offline save");
        service.openListening(channel,hello,prefs);
        JSONObject update=outgoing(channel,bytes).getJSONObject("settings");
        require(update.getBoolean(Listening.CONTINUOUS) && update.getBoolean(Listening.VOICE)
                && update.getString(Listening.PHRASE).equals("Green leaf"),"Phone did not override PC defaults");
        service.receiveListening(channel,ack.put("ok",false));
        runOnMainSync(()->{
            screen.render();
            require(!screen.primary.isEnabled() && screen.settings.isEnabled(),"Rejected sync must permit repair");
            screen.settings.performClick();
            ListeningSheet sheet=(ListeningSheet)screen.picker;
            sheet.save.performClick();
        });
        require(outgoing(channel,bytes).getJSONObject("settings").toString().equals(update.toString()),"Retry changed settings");
        service.receiveListening(channel,ack.put("ok",true).put("settings",update));
        runOnMainSync(()->{
            screen.render();
            require(screen.primary.isEnabled(),"Record still blocked after recovery");
            screen.settings.performClick();
            ListeningSheet sheet=(ListeningSheet)screen.picker;
            sheet.phrase.setText("green radish");
        });
        preview("listening-settings");
        runOnMainSync(()->((ListeningSheet)screen.picker).save.performClick());
        JSONObject edited=outgoing(channel,bytes).getJSONObject("settings");
        require(edited.getString(Listening.PHRASE).equals("green radish"),"Connected edit did not sync");
        service.receiveListening(channel,ack.put("settings",edited));
        runOnMainSync(screen::render);
        require(service.applied.voice && "green radish".equals(service.applied.phrase),"Lost confirmed phrase");
        runOnMainSync(()->checkNoHint(screen));
        service.openListening(channel,hello,prefs);
        JSONObject restored=outgoing(channel,bytes).getJSONObject("settings");
        require(restored.getBoolean(Listening.VOICE) && restored.getBoolean(Listening.CONTINUOUS)
                && "green radish".equals(restored.getString(Listening.PHRASE)),"Reconnection lost enabled phrase");
        service.receiveListening(channel,ack.put("settings",restored));
        runOnMainSync(screen::render);
        preview("listening-enabled");
        runOnMainSync(()->{
            screen.mode.performClick();
            require(!screen.primary.isEnabled(),"Recording available during sync");
        });
        JSONObject off=outgoing(channel,bytes).getJSONObject("settings");
        runOnMainSync(screen.mode::performClick);
        JSONObject on=outgoing(channel,bytes).getJSONObject("settings");
        require(!off.getBoolean(Listening.CONTINUOUS) && on.getBoolean(Listening.CONTINUOUS),"Edit order");
        service.receiveListening(channel,ack.put("settings",off));
        runOnMainSync(()->{
            screen.render();
            require(screen.mode.isChecked() && !screen.primary.isEnabled(),"Stale confirmation lost the latest edit");
        });
        service.receiveListening(channel,ack.put("settings",on));
        service.openListening(channel,new JSONObject(),prefs);
        service.actions.submit(()->{}).get();
        require(bytes.size()==0 && service.applied==null,"Unsupported PC got settings");
        MicService.linked=false;
        prefs.edit().remove("continuous").remove(Listening.VOICE).remove(Listening.PHRASE).apply();
    }

    private void continuousInput(MainActivity screen,MicService service,Wire channel,ByteArrayOutputStream bytes) throws Exception {
        String id=UUID.randomUUID().toString();
        try {
            runOnMainSync(()->{
                MicService.linked=MicService.canEnter=true;
                MicService.canContinuous=false;
                screen.selected="Desktop PC";
                screen.render();
                require(!screen.mode.isShown(),"Old desktop exposed unsupported mode");
                MicService.canContinuous=true;
                screen.render();
                require(screen.mode.isEnabled(),"Switch missing");
            });
            waitForIdleSync();
            if(screen.mode.isChecked()) tap(screen,"Continuous input");
            tap(screen,"Continuous input");
            require(screen.getPreferences(0).getBoolean("continuous",false),"Mode was not saved");
            preview("continuous-ready");
            runOnMainSync(screen.primary::performClick);
            JSONObject request=outgoing(channel,bytes);
            require("request_start".equals(request.getString("op")) && request.getBoolean("continuous"),"Missing mode");
            // Drive a desktop-confirmed take without writing PCM into the control fixture.
            runOnMainSync(()->{
                service.takeId=id;
                MicService.continuous=MicService.recording=true;
                MicService.startedAt=SystemClock.elapsedRealtime()-72000;
                float[] peaks=new float[VoiceBands.COUNT];
                for(int i=0;i<peaks.length;i++) peaks[i]=(float)(.48+.27*Math.cos(i*.64)+.17*Math.sin(i*2.4));
                MicService.spectrum=peaks;
                screen.render();
                require(!screen.clock.isShown() && screen.clock.length()==0,"Listening exposed elapsed time");
                require("Listening".contentEquals(screen.state.getText()),"Missing listening status");
                checkNoHint(screen);
                require(screen.mode.isChecked() && !screen.mode.isEnabled() && !screen.settings.isEnabled(),"Settings active during take");
                require(screen.enter.isEnabled() && screen.enter.isShown(),"Enter missing while listening");
            });
            waitForIdleSync();
            require(bytes.size()==0,"Unexpected automatic Enter");
            preview("continuous-live");
            if(previews) {
                runOnMainSync(screen.themeButton::performClick);
                preview("continuous-alt");
                runOnMainSync(screen.themeButton::performClick);
            }
            tap(screen,"Enter on PC");
            JSONObject key=outgoing(channel,bytes);
            require("request_enter".equals(key.getString("op")) && id.equals(key.getString("id")),"Unscoped key");
            service.receiveEnter(new JSONObject().put("id","old").put("ok",true));
            service.requestEnter();
            require(MicService.enterPending && bytes.size()==0,"Pending key replayed or acknowledged by wrong take");
            service.receiveEnter(new JSONObject().put("id",id).put("ok",true));
            runOnMainSync(()->{
                screen.render();
                require(MicService.recording && screen.enter.isEnabled(),"Enter stopped input");
                screen.primary.performClick();
            });
            require("request_stop".equals(outgoing(channel,bytes).getString("op")),"Stop unavailable");
            runOnMainSync(()->{
                MicService.recording=MicService.continuous=false;
                MicService.spectrum=null;
                screen.render();
                // A regular desktop take temporarily overrides the saved phone preference.
                MicService.recording=true;
                screen.render();
                require(!screen.enter.isEnabled() && !screen.mode.isChecked(),"Normal take exposed Enter");
                require(screen.clock.isShown() && screen.clock.length()>0,"Regular recording lost its timer");
                MicService.continuous=true;
                screen.render();
                require(!screen.clock.isShown() && screen.clock.length()==0,"Stale timer after mode change");
                MicService.recording=MicService.continuous=false;
                MicService.transcribing=true;
                screen.render();
                require(!screen.clock.isShown(),"Continuous stop revealed elapsed time");
                checkNoHint(screen);
                MicService.transcribing=false;
                MicService.recording=false;
                screen.render();
                require(screen.mode.isChecked(),"Desktop override erased preference");
            });
            tap(screen,"Continuous input");
        } finally {
            MicService.linked=MicService.canEnter=MicService.canContinuous=MicService.recording=MicService.continuous=false;
            MicService.spectrum=null;
            MicService.enterResult=0;
            MicService.enterPending=false;
        }
    }

    private void verifyPcm() throws IOException {
        class Sink extends ByteArrayOutputStream {
            int writes;
            @Override public void write(byte[] data,int offset,int length) {
                writes++;
                super.write(data,offset,length);
            }
        }
        Sink sink=new Sink();
        Wire wire=new Wire(null,sink);
        UUID id=UUID.randomUUID();
        short[] samples=new short[VoiceBands.SIZE];
        Wire.Pcm packet=new Wire.Pcm(id,samples.length);
        for(int n=samples.length;n>0;n--) {
            for(int i=0;i<n;i++) samples[i]=(short)(n-127*i);
            sink.reset();
            wire.audio(packet,samples,n);
            DataInputStream in=new DataInputStream(new ByteArrayInputStream(sink.toByteArray()));
            require(in.readInt()==17+2*n && in.readUnsignedByte()==Wire.PCM,"Bad audio header");
            require(in.readLong()==id.getMostSignificantBits() && in.readLong()==id.getLeastSignificantBits(),
                    "Wrong audio session");
            for(int i=0;i<n;i++)
                require(Short.reverseBytes(in.readShort())==samples[i],"Changed microphone sample");
            require(in.read()==-1,"Stale audio tail");
        }
        require(sink.writes==samples.length,"Expected one write per audio frame");
        for(int n:new int[]{0,-1,samples.length+1}) {
            try {
                wire.audio(packet,samples,n);
                throw new AssertionError("Invalid audio size accepted");
            } catch(IOException expected) {}
        }
        require(sink.writes==samples.length,"Invalid audio reached the stream");
    }

    @Override public void onStart() {
        Bundle result=new Bundle();
        Context context=getTargetContext();
        try {
            require(Build.FINGERPRINT.startsWith("google/sdk_gphone") || Build.PRODUCT.startsWith("sdk_gphone"),"This check is restricted to the owned emulator");
            verifyPcm();
            result.putInt("verified_pcm_lengths",VoiceBands.SIZE);
            MainActivity screen=(MainActivity)startActivitySync(new Intent(context,MainActivity.class).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
            if(controlsOnly) {
                ByteArrayOutputStream controlFrames=new ByteArrayOutputStream();
                MicService fake=new MicService();
                fake.wire=new Wire(new ByteArrayInputStream(new byte[0]),controlFrames);
                fake.running=true;
                MicService.instance=fake;
                try {
                    listeningSettings(screen,fake,fake.wire,controlFrames);
                    result.putBoolean("listening_settings_and_sync",true);
                    continuousInput(screen,fake,fake.wire,controlFrames);
                    result.putBoolean("continuous_input_and_live_enter",true);
                    result.putBoolean("emulator_controls_only",true);
                    result.putBoolean("physical_bluetooth_or_phone",false);
                    result.putBoolean("passed",true);
                    finish(Activity.RESULT_OK,result);
                } finally {
                    fake.running=false;
                    fake.actions.shutdownNow(); fake.watchdog.shutdownNow();
                    MicService.instance=null;
                }
                return;
            }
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
            listeningSettings(screen,service,fixture,bytes);
            result.putBoolean("listening_settings_and_sync",true);
            continuousInput(screen,service,fixture,bytes);
            result.putBoolean("continuous_input_and_live_enter",true);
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
