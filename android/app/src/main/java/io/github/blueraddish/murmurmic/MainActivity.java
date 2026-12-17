package io.github.blueraddish.murmurmic;

import android.Manifest;
import android.app.*;
import android.bluetooth.*;
import android.content.*;
import android.content.pm.PackageManager;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.os.*;
import android.provider.Settings;
import android.view.*;
import android.widget.*;
import java.util.*;

public class MainActivity extends Activity {
    final Handler handler=new Handler(Looper.getMainLooper());
    final ArrayList<BluetoothDevice> computers=new ArrayList<>();
    TextView state,detail,error;
    Button link,record;
    Spinner device;
    ProgressBar meter;
    boolean resumed;
    int ink,muted,accent,paper;
    @Override public void onCreate(Bundle saved) {
        super.onCreate(saved);
        ink=getColor(R.color.ink); muted=getColor(R.color.muted); accent=getColor(R.color.accent); paper=getColor(R.color.paper);
        ScrollView scroll=new ScrollView(this); scroll.setBackgroundColor(getColor(R.color.canvas)); scroll.setFillViewport(true);
        LinearLayout page=new LinearLayout(this); page.setOrientation(LinearLayout.VERTICAL); page.setPadding(dp(24),dp(20),dp(24),dp(28)); scroll.addView(page);
        page.setOnApplyWindowInsetsListener((v,insets)-> { v.setPadding(dp(24),dp(20)+insets.getSystemWindowInsetTop(),dp(24),dp(28)+insets.getSystemWindowInsetBottom()); return insets; });
        ImageView mark=new ImageView(this); mark.setImageResource(R.drawable.murmur_mark); page.addView(mark,new LinearLayout.LayoutParams(dp(48),dp(48)));
        page.addView(text("Murmur Mic",30,true,ink),lp(0,8));
        page.addView(text("Your phone microphone. Your PC does the typing.",16,false,muted),lp(8,24));
        LinearLayout card=new LinearLayout(this); card.setOrientation(LinearLayout.VERTICAL); card.setPadding(dp(20),dp(20),dp(20),dp(20));
        GradientDrawable background=new GradientDrawable(); background.setColor(paper); background.setCornerRadius(dp(20)); card.setBackground(background); page.addView(card,lp(0,20));
        state=text("Microphone off",23,true,ink); card.addView(state);
        detail=text("Pair this phone with your PC in Bluetooth settings, then choose the PC below.",15,false,muted); card.addView(detail,lp(10,16));
        meter=new ProgressBar(this,null,android.R.attr.progressBarStyleHorizontal); meter.setMax(100); card.addView(meter,new LinearLayout.LayoutParams(-1,dp(10)));
        record=new Button(this); record.setText("Record on PC"); record.setTextSize(18); record.setMinHeight(dp(64)); record.setOnClickListener(v->{ MicService service=MicService.instance; if(service!=null) service.request(!MicService.recording); }); card.addView(record,lp(18,0));
        page.addView(text("PAIRED COMPUTER",12,true,muted),lp(0,6));
        device=new Spinner(this); page.addView(device,new LinearLayout.LayoutParams(-1,dp(56)));
        Button pairing=new Button(this); pairing.setText("Bluetooth settings"); pairing.setOnClickListener(v->startActivity(new Intent(Settings.ACTION_BLUETOOTH_SETTINGS))); page.addView(pairing,lp(6,4));
        link=new Button(this); link.setText("Enable Bluetooth link"); link.setOnClickListener(v->toggle()); page.addView(link,lp(4,8));
        boolean dark=(getResources().getConfiguration().uiMode & android.content.res.Configuration.UI_MODE_NIGHT_MASK)==android.content.res.Configuration.UI_MODE_NIGHT_YES;
        error=text("",14,false,dark?0xffffb4ab:0xff9b2828); page.addView(error,lp(4,12));
        page.addView(text("On your PC: open Murmur → Phone microphone, choose this phone and connect. You can then record here or use Ctrl+Win on the PC.\n\nAudio travels over paired Bluetooth. Speech recognition runs locally on the PC. The link keeps working with the screen off; stop it here or from the notification.",14,false,muted));
        setContentView(scroll); refreshDevices();
    }
    int dp(int n) { return Math.round(n*getResources().getDisplayMetrics().density); }
    LinearLayout.LayoutParams lp(int top,int bottom) { LinearLayout.LayoutParams p=new LinearLayout.LayoutParams(-1,-2); p.setMargins(0,dp(top),0,dp(bottom)); return p; }
    TextView text(String value,int size,boolean bold,int color) { TextView t=new TextView(this); t.setText(value); t.setTextSize(size); t.setTextColor(color); t.setLineSpacing(dp(3),1); if(bold)t.setTypeface(null,Typeface.BOLD); return t; }
    boolean permitted() { return checkSelfPermission(Manifest.permission.RECORD_AUDIO)==PackageManager.PERMISSION_GRANTED && (Build.VERSION.SDK_INT<31 || checkSelfPermission(Manifest.permission.BLUETOOTH_CONNECT)==PackageManager.PERMISSION_GRANTED); }
    void permissions() {
        ArrayList<String> needed=new ArrayList<>();
        if(checkSelfPermission(Manifest.permission.RECORD_AUDIO)!=PackageManager.PERMISSION_GRANTED) needed.add(Manifest.permission.RECORD_AUDIO);
        if(Build.VERSION.SDK_INT>=31 && checkSelfPermission(Manifest.permission.BLUETOOTH_CONNECT)!=PackageManager.PERMISSION_GRANTED) needed.add(Manifest.permission.BLUETOOTH_CONNECT);
        if(Build.VERSION.SDK_INT>=33 && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS)!=PackageManager.PERMISSION_GRANTED) needed.add(Manifest.permission.POST_NOTIFICATIONS);
        if(!needed.isEmpty()) requestPermissions(needed.toArray(new String[0]),7);
    }
    void refreshDevices() {
        computers.clear(); ArrayList<String> names=new ArrayList<>();
        try {
            BluetoothAdapter adapter=getSystemService(BluetoothManager.class).getAdapter();
            if(adapter!=null && (Build.VERSION.SDK_INT<31 || checkSelfPermission(Manifest.permission.BLUETOOTH_CONNECT)==PackageManager.PERMISSION_GRANTED)) {
                computers.addAll(adapter.getBondedDevices()); computers.sort(Comparator.comparing(d->d.getName()==null?d.getAddress():d.getName()));
                for(BluetoothDevice d:computers) names.add((d.getName()==null?"Paired device":d.getName())+"\n"+d.getAddress());
            }
        } catch(Exception e) { error.setText("Allow nearby-device access to list paired computers."); }
        if(names.isEmpty()) names.add("Pair your computer in Bluetooth settings");
        ArrayAdapter<String> adapter=new ArrayAdapter<>(this,android.R.layout.simple_spinner_dropdown_item,names); device.setAdapter(adapter);
        String previous=getPreferences(0).getString("pc","");
        for(int i=0;i<computers.size();i++) if(computers.get(i).getAddress().equals(previous)) device.setSelection(i);
    }
    void toggle() {
        if(MicService.instance!=null) { stopService(new Intent(this,MicService.class)); return; }
        if(!permitted()) { permissions(); return; }
        if(computers.isEmpty()) { error.setText("Pair this phone with the PC in Bluetooth settings first."); return; }
        BluetoothAdapter bluetooth=getSystemService(BluetoothManager.class).getAdapter();
        if(bluetooth==null || !bluetooth.isEnabled()) { error.setText("Turn Bluetooth on in settings, then try again."); return; }
        String pc=computers.get(device.getSelectedItemPosition()).getAddress(); getPreferences(0).edit().putString("pc",pc).apply();
        MicService.problem=""; error.setText("");
        startForegroundService(new Intent(this,MicService.class).putExtra("pc",pc));
    }
    final Runnable tick=new Runnable() { public void run() {
        if(!resumed) return;
        boolean active=MicService.instance!=null;
        state.setText(MicService.recording?"Recording phone mic":MicService.linked?"Ready to record":"Microphone off");
        detail.setText(active?MicService.status:"Pair your PC, choose it below, then enable the Bluetooth link.");
        record.setEnabled(MicService.linked); record.setText(MicService.recording?"Stop & transcribe":"Record on PC");
        meter.setProgress(Math.min(100,(int)(MicService.level*300)));
        link.setText(active?"Disable Bluetooth link":"Enable Bluetooth link"); device.setEnabled(!active);
        if(!MicService.problem.isEmpty()) error.setText(MicService.problem);
        else if(active) error.setText("");
        handler.postDelayed(this,200);
    }};
    @Override protected void onResume() { super.onResume(); resumed=true; refreshDevices(); handler.post(tick); }
    @Override protected void onPause() { resumed=false; handler.removeCallbacks(tick); super.onPause(); }
    @Override public void onRequestPermissionsResult(int code,String[] permissions,int[] results) { super.onRequestPermissionsResult(code,permissions,results); refreshDevices(); if(!permitted()) error.setText("Microphone and nearby-device access are needed. You can enable them in Android app settings."); else error.setText("Permissions ready. Choose your PC and enable the link."); }
}
