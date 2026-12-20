package io.github.blueraddish.murmurmic;

import android.Manifest;
import android.app.*;
import android.bluetooth.*;
import android.content.*;
import android.content.pm.PackageManager;
import android.content.res.ColorStateList;
import android.graphics.*;
import android.graphics.drawable.*;
import android.net.Uri;
import android.os.*;
import android.provider.Settings;
import android.view.*;
import android.widget.*;
import java.util.*;

public class MainActivity extends Activity {
    final Handler handler = new Handler(Looper.getMainLooper());
    final ArrayList<BluetoothDevice> computers = new ArrayList<>();
    TextView state, detail, badge, error, clock;
    Button primary, secondary, chooser;
    SignalView signal;
    BluetoothAdapter bluetooth;
    int ink, muted, accent, paper, stop, onAccent;
    String selected="", localError="", lastRender="";
    boolean denied, enabled, resumed;
    long pendingUntil;
    boolean pendingStart;
    int dp(int unit) { return Math.round(unit*getResources().getDisplayMetrics().density); }
    LinearLayout.LayoutParams row(int gap) {
        LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(-1,-2);
        p.topMargin=dp(gap);
        return p;
    }
    TextView label(String value,int size,int color,boolean bold) {
        TextView t=new TextView(this);
        t.setText(value); t.setTextSize(size); t.setTextColor(color);
        t.setGravity(Gravity.CENTER); t.setLineSpacing(dp(2),1);
        if(bold) t.setTypeface(Typeface.create("sans-serif-medium",Typeface.NORMAL));
        return t;
    }
    GradientDrawable plate(int color,int radius) {
        GradientDrawable d=new GradientDrawable();
        d.setColor(color); d.setCornerRadius(dp(radius));
        return d;
    }
    Button button(int size) {
        Button b=new Button(this);
        b.setAllCaps(false); b.setTextSize(size); b.setMinHeight(dp(52)); b.setMinimumHeight(dp(52));
        b.setPadding(dp(16),dp(12),dp(16),dp(12)); b.setStateListAnimator(null);
        b.setTypeface(Typeface.create("sans-serif-medium",Typeface.NORMAL));
        return b;
    }
    void paint(Button b,int bg,int fg) {
        GradientDrawable base=plate(bg,18);
        b.setBackground(new RippleDrawable(ColorStateList.valueOf((fg&0x00ffffff)|0x32000000),base,plate(Color.WHITE,18)));
        b.setTextColor(fg);
    }
    @Override public void onCreate(Bundle saved) {
        super.onCreate(saved);
        ink=getColor(R.color.ink); muted=getColor(R.color.muted); accent=getColor(R.color.accent);
        paper=getColor(R.color.paper); stop=getColor(R.color.stop); onAccent=getColor(R.color.onAccent);
        bluetooth=getSystemService(BluetoothManager.class).getAdapter();
        selected=getPreferences(0).getString("pc","");
        denied=getPreferences(0).getBoolean("denied",false);
        ScrollView scroll=new ScrollView(this);
        scroll.setBackgroundColor(getColor(R.color.canvas)); scroll.setFillViewport(true);
        LinearLayout page=new LinearLayout(this);
        page.setOrientation(LinearLayout.VERTICAL); page.setGravity(Gravity.CENTER_HORIZONTAL);
        scroll.addView(page);
        boolean compact=getResources().getConfiguration().screenWidthDp<340 || getResources().getConfiguration().screenHeightDp<580;
        int margin=Math.max(dp(compact?16:24),(getResources().getDisplayMetrics().widthPixels-dp(480))/2);
        page.setPadding(margin,dp(16),margin,dp(16));
        scroll.setOnApplyWindowInsetsListener((v,insets)-> {
            int side=margin;
            page.setPadding(side+insets.getSystemWindowInsetLeft(),dp(16)+insets.getSystemWindowInsetTop(),
                side+insets.getSystemWindowInsetRight(),dp(16)+insets.getSystemWindowInsetBottom());
            return insets;
        });
        LinearLayout header=new LinearLayout(this); header.setGravity(Gravity.CENTER_VERTICAL);
        ImageView mark=new ImageView(this); mark.setImageResource(R.drawable.murmur_mark);
        mark.setColorFilter(accent); header.addView(mark,dp(36),dp(36));
        TextView name=label("Murmur Mic",compact?16:20,ink,true);
        name.setGravity(Gravity.START|Gravity.CENTER_VERTICAL); name.setPadding(dp(7),0,dp(4),0);
        header.addView(name,new LinearLayout.LayoutParams(0,-2,1));
        badge=label("",13,accent,true); badge.setPadding(dp(12),dp(7),dp(12),dp(7));
        header.addView(badge); page.addView(header,row(0));
        page.addView(new Space(this),new LinearLayout.LayoutParams(-1,dp(16),1));
        signal=new SignalView(this);
        int height=compact?104:Math.max(132,Math.min(226,getResources().getConfiguration().screenHeightDp/4));
        page.addView(signal,new LinearLayout.LayoutParams(-1,dp(height)));
        clock=label("",18,stop,true); clock.setFontFeatureSettings("tnum"); page.addView(clock,row(4));
        state=label("",compact?24:30,ink,true); state.setLetterSpacing(-.025f);
        state.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE); page.addView(state,row(6));
        detail=label("",compact?14:16,muted,false); detail.setMaxWidth(dp(345));
        page.addView(detail,new LinearLayout.LayoutParams(-2,-2)); detail.setPadding(dp(4),dp(10),dp(4),dp(4));
        page.addView(new Space(this),new LinearLayout.LayoutParams(-1,dp(20),1));
        chooser=button(16); paint(chooser,paper,ink); chooser.setOnClickListener(v->selectComputer());
        page.addView(chooser,row(0));
        error=label("",15,stop,false); error.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        page.addView(error,row(10));
        primary=button(compact?16:18); primary.setMinHeight(dp(60)); primary.setOnClickListener(v->act());
        page.addView(primary,row(12));
        secondary=button(15); paint(secondary,Color.TRANSPARENT,accent);
        secondary.setOnClickListener(v->{
            if(MicService.instance!=null) disconnect();
            else if(permitted()) pairing();
            else showHelp();
        });
        page.addView(secondary,row(4));
        page.addView(label("Speech is transcribed locally on your PC",13,muted,false),row(12));
        setContentView(scroll);
    }
    void showHelp() {
        new AlertDialog.Builder(this).setTitle("Connect to Murmur")
            .setMessage("1. Allow microphone and nearby device access. The mic stays off until recording starts.\n\n2. Pair your phone and PC in Bluetooth settings, then choose your PC here.\n\n3. Open Phone microphone in Murmur on the PC and connect.")
            .setPositiveButton("Got it",null).show();
    }
    boolean permitted() {
        return checkSelfPermission(Manifest.permission.RECORD_AUDIO)==PackageManager.PERMISSION_GRANTED &&
            (Build.VERSION.SDK_INT<31 || checkSelfPermission(Manifest.permission.BLUETOOTH_CONNECT)==PackageManager.PERMISSION_GRANTED);
    }
    void permissions() {
        ArrayList<String> needed=new ArrayList<>();
        if(checkSelfPermission(Manifest.permission.RECORD_AUDIO)!=PackageManager.PERMISSION_GRANTED) needed.add(Manifest.permission.RECORD_AUDIO);
        if(Build.VERSION.SDK_INT>=31 && checkSelfPermission(Manifest.permission.BLUETOOTH_CONNECT)!=PackageManager.PERMISSION_GRANTED) needed.add(Manifest.permission.BLUETOOTH_CONNECT);
        if(Build.VERSION.SDK_INT>=33 && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS)!=PackageManager.PERMISSION_GRANTED) needed.add(Manifest.permission.POST_NOTIFICATIONS);
        if(!needed.isEmpty()) requestPermissions(needed.toArray(new String[0]),7);
    }
    void pairing() { startActivity(new Intent(Settings.ACTION_BLUETOOTH_SETTINGS)); }
    String name(BluetoothDevice d) {
        try { if(d.getName()!=null && !d.getName().isEmpty()) return d.getName(); }
        catch(SecurityException ignored) {}
        return d.getAddress();
    }
    String computer() {
        for(BluetoothDevice d:computers) if(selected.equals(d.getAddress())) return name(d);
        return selected;
    }
    void refreshDevices() {
        computers.clear(); enabled=false; lastRender="";
        if(!permitted() || bluetooth==null) return;
        try {
            enabled=bluetooth.isEnabled();
            if(enabled) {
                computers.addAll(bluetooth.getBondedDevices());
                computers.sort(Comparator.comparing(this::name));
                if(computers.stream().noneMatch(d->d.getAddress().equals(selected))) selected="";
                if(selected.isEmpty() && computers.size()==1) selected=computers.get(0).getAddress();
            }
        } catch(SecurityException e) { localError="Allow nearby device access in Android settings."; }
    }
    void selectComputer() {
        ArrayList<BluetoothDevice> snapshot=new ArrayList<>(computers);
        String[] labels=new String[snapshot.size()];
        for(int i=0;i<labels.length;i++) labels[i]=name(snapshot.get(i))+"\n"+snapshot.get(i).getAddress();
        new AlertDialog.Builder(this).setTitle("Choose your computer").setItems(labels,(dialog,index)->{
            selected=snapshot.get(index).getAddress();
            getPreferences(0).edit().putString("pc",selected).apply();
            localError=""; render();
        }).setNegativeButton("Cancel",null).show();
    }
    void disconnect() {
        MicService.problem=""; pendingUntil=0; localError="";
        stopService(new Intent(this,MicService.class));
    }
    void act() {
        localError=""; MicService.problem="";
        MicService service=MicService.instance;
        if(service!=null) {
            if(!MicService.linked) disconnect();
            else if(pendingUntil==0) {
                pendingStart=!MicService.recording; pendingUntil=SystemClock.elapsedRealtime()+6000;
                service.request(pendingStart);
            }
        } else if(!permitted()) {
            if(denied) startActivity(new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS,Uri.parse("package:"+getPackageName())));
            else permissions();
        } else {
            refreshDevices();
            if(!enabled || computers.isEmpty()) pairing();
            else if(selected.isEmpty()) selectComputer();
            else {
                getPreferences(0).edit().putString("pc",selected).apply();
                try { startForegroundService(new Intent(this,MicService.class).putExtra("pc",selected)); }
                catch(RuntimeException e) { localError="Could not enable the link. Check Bluetooth and microphone permissions."; }
            }
        }
        render();
    }
    void render() {
        boolean active=MicService.instance!=null, linked=MicService.linked, live=MicService.recording;
        long now=SystemClock.elapsedRealtime();
        if(!linked || live==pendingStart || !MicService.problem.isEmpty()) pendingUntil=0;
        if(pendingUntil>0 && now>=pendingUntil) { pendingUntil=0; localError="No response from Murmur. Check your PC and try again."; }
        signal.sample(live,MicService.level);
        if(live) {
            long s=Math.max(0,now-MicService.startedAt)/1000;
            String elapsed=String.format(Locale.ROOT,"%02d:%02d",s/60,s%60);
            if(!elapsed.contentEquals(clock.getText())) clock.setText(elapsed);
        }
        String status=MicService.status, problem=MicService.problem.isEmpty()?localError:MicService.problem;
        String key=Arrays.asList(active,linked,live,permitted(),denied,enabled,computers.size(),selected,status,problem,pendingUntil).toString();
        if(key.equals(lastRender)) return;
        lastRender=key;
        String title,hint,action,other="";
        boolean pick=false;
        if(linked) {
            title=live?"Recording":status.startsWith("Transcribing")?"Transcribing…":"Ready to record";
            hint=live?"Using the built-in microphone. Stop to transcribe on your PC.":
                status.startsWith("Transcribed")?"Transcribed on your PC. Tap Record to start again.":
                status.startsWith("Select")?status:"Tap Record here or hold Ctrl + Win on your PC.";
            action=live?"Stop & transcribe":"Record";
            other=live?"":"Disconnect";
        } else if(active) {
            title="Waiting for your PC"; hint="Open Phone microphone in Murmur on your PC. Select this phone and connect.";
            action="Cancel connection";
        } else if(!permitted()) {
            title=denied?"Allow access":"Phone microphone";
            hint=denied?"Microphone and nearby device access are needed. Open Permissions in app settings.":
                "Allow microphone and Bluetooth access to dictate into the active app on your PC.";
            action=denied?"Open app settings":"Allow access"; other="How it works";
        } else if(!enabled || computers.isEmpty()) {
            title=enabled?"Pair your PC":"Turn on Bluetooth";
            hint="Pair this phone with your PC in Bluetooth settings, then return here to connect.";
            action="Bluetooth settings";
        } else {
            title=selected.isEmpty()?"Choose your PC":"Link your PC";
            hint="Enable the link here, then connect from Phone microphone in Murmur on your PC.";
            action=selected.isEmpty()?"Choose computer":"Enable Bluetooth link";
            pick=!selected.isEmpty(); other="Bluetooth settings";
        }
        badge.setText(live?"●  Live":linked?"●  Linked":"Mic off");
        badge.setTextColor(live?onAccent:accent); badge.setBackground(plate(live?stop:getColor(R.color.soft),99));
        clock.setVisibility(live?View.VISIBLE:View.GONE);
        state.setText(title); detail.setText(hint);
        chooser.setVisibility(pick?View.VISIBLE:View.GONE);
        if(pick) chooser.setText(computer()+"    ▾");
        if(active) detail.setText(computer()+"\n"+hint);
        error.setText(problem); error.setVisibility(problem.isEmpty()?View.GONE:View.VISIBLE);
        primary.setEnabled(pendingUntil==0);
        primary.setText(pendingUntil==0?action:pendingStart?"Starting…":"Stopping…");
        paint(primary,live?stop:accent,onAccent);
        signal.setOnClickListener(linked?v->primary.performClick():null);
        signal.setClickable(linked && pendingUntil==0);
        secondary.setText(other); secondary.setVisibility(live?View.INVISIBLE:other.isEmpty()?View.GONE:View.VISIBLE);
    }
    final Runnable tick=new Runnable() { public void run() {
        if(!resumed) return;
        render(); handler.postDelayed(this,MicService.recording?80:250);
    }};
    @Override protected void onResume() {
        super.onResume(); resumed=true;
        if(permitted()) { denied=false; localError=""; }
        refreshDevices(); handler.post(tick);
    }
    @Override protected void onPause() { resumed=false; handler.removeCallbacks(tick); super.onPause(); }
    @Override public void onRequestPermissionsResult(int code,String[] permissions,int[] results) {
        super.onRequestPermissionsResult(code,permissions,results);
        denied=!permitted(); getPreferences(0).edit().putBoolean("denied",denied).apply();
        refreshDevices(); render();
    }
}
