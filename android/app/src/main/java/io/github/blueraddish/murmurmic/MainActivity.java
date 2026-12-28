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
    TextView state, detail, error, clock, name;
    ScrollView scroll;
    ImageView mark;
    RecorderTheme theme;
    Button primary;
    int actionGap;
    Switch mode;
    ImageButton devices, history, settings, themeButton, enter;
    RecorderRow actions;
    Dialog picker;
    SignalView signal;
    BluetoothAdapter bluetooth;
    int ink, muted, accent, paper, stop;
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
    RippleDrawable ripple(int bg,int fg,int radius) {
        GradientDrawable base=plate(bg,radius);
        return new RippleDrawable(ColorStateList.valueOf((fg&0x00ffffff)|0x32000000),base,plate(Color.WHITE,radius));
    }
    Button button(int size) {
        Button b=new Button(this);
        b.setAllCaps(false); b.setTextSize(size); b.setMinHeight(dp(52)); b.setMinimumHeight(dp(52));
        b.setPadding(dp(16),dp(12),dp(16),dp(12)); b.setStateListAnimator(null);
        b.setTypeface(Typeface.create("sans-serif-medium",Typeface.NORMAL));
        return b;
    }
    ImageButton icon(String title,int drawable) {
        ImageButton b=new ImageButton(this);
        b.setContentDescription(title); b.setImageResource(drawable);
        b.setColorFilter(ink); b.setBackground(ripple(paper,ink,48));
        b.setScaleType(ImageView.ScaleType.CENTER); b.setPadding(0,0,0,0);
        return b;
    }
    @Override public void onCreate(Bundle saved) {
        super.onCreate(saved);
        loadColors(new RecorderTheme(this));
        bluetooth=getSystemService(BluetoothManager.class).getAdapter();
        selected=getPreferences(0).getString("pc","");
        denied=getPreferences(0).getBoolean("denied",false);
        // Draw the trace all the way to the edge, including behind gesture navigation.
        Window window=getWindow();
        if(Build.VERSION.SDK_INT>=30) window.setDecorFitsSystemWindows(false);
        else window.getDecorView().setSystemUiVisibility(View.SYSTEM_UI_FLAG_LAYOUT_STABLE |
            View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN | View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION);
        int screenHeight=getResources().getConfiguration().screenHeightDp;
        boolean compact=getResources().getConfiguration().screenWidthDp<340 || screenHeight<580;
        int margin=dp(compact?16:22);
        int base=dp(Math.max(54,Math.min(192,screenHeight/5)));
        scroll=new ScrollView(this);
        scroll.setFillViewport(true);
        LinearLayout page=new LinearLayout(this);
        page.setOrientation(LinearLayout.VERTICAL);
        scroll.addView(page);

        LinearLayout header=new LinearLayout(this);
        header.setGravity(Gravity.CENTER_VERTICAL); header.setPadding(margin,dp(10),margin,0);
        mark=new ImageView(this); mark.setImageResource(R.drawable.murmur_mark);
        int width=getResources().getConfiguration().screenWidthDp;
        int gap=dp(width<380?4:8);
        int logo=dp(width<380?26:32);
        header.addView(mark,logo,logo);
        String variant=BuildConfig.LAB?"Lab":"Mic";
        name=label(width<370?variant:"Murmur "+variant,compact?16:19,ink,true);
        name.setGravity(Gravity.START|Gravity.CENTER_VERTICAL); name.setPadding(dp(6),0,dp(6),0);
        name.setLetterSpacing(-.025f);
        name.setSingleLine(true);
        name.setAutoSizeTextTypeUniformWithConfiguration(12,compact?16:19,1,android.util.TypedValue.COMPLEX_UNIT_SP);
        name.setEllipsize(android.text.TextUtils.TruncateAt.END);
        header.addView(name,new LinearLayout.LayoutParams(0,-2,1));
        settings=icon("Settings",R.drawable.ic_settings);
        settings.setTooltipText("Listening settings");
        settings.setOnClickListener(v->new ListeningSheet(this).open());
        header.addView(settings,dp(48),dp(48));
        header.addView(new Space(this),gap,1);
        history=icon("History",R.drawable.ic_history);
        history.setOnClickListener(v->startActivity(new Intent(this,HistoryActivity.class)));
        header.addView(history,dp(48),dp(48));
        header.addView(new Space(this),gap,1);
        devices=icon("Devices",R.drawable.ic_devices);
        devices.setOnClickListener(v->selectComputer());
        header.addView(devices,dp(48),dp(48));
        header.addView(new Space(this),gap,1);
        themeButton=icon("Switch to light mode",R.drawable.ic_sun);
        themeButton.setOnClickListener(v->{
            loadColors(theme.toggle(this));
            applyColors();
            render();
        });
        header.addView(themeButton,dp(48),dp(48));
        page.addView(header,row(0));

        FrameLayout scene=new FrameLayout(this);
        signal=new SignalView(this);
        scene.addView(signal,new FrameLayout.LayoutParams(-1,base*2,Gravity.BOTTOM));
        page.addView(scene,new LinearLayout.LayoutParams(-1,-2,1));

        // The status owns the flexible space, leaving the thumb controls anchored.
        LinearLayout column=new LinearLayout(this);
        column.setOrientation(LinearLayout.VERTICAL);
        scene.addView(column,new FrameLayout.LayoutParams(-1,-1));
        FrameLayout center=new FrameLayout(this);
        center.setBackground(signal.spotlight);
        column.addView(center,new LinearLayout.LayoutParams(-1,-2,1));
        LinearLayout readout=new LinearLayout(this);
        readout.setOrientation(LinearLayout.VERTICAL);
        readout.setGravity(Gravity.CENTER);
        readout.setPadding(margin,dp(22),margin,dp(22));
        center.addView(readout,new FrameLayout.LayoutParams(-1,-2,Gravity.CENTER));
        LinearLayout controls=new LinearLayout(this);
        controls.setOrientation(LinearLayout.VERTICAL); controls.setGravity(Gravity.CENTER_HORIZONTAL);
        controls.setPadding(margin,0,margin,base+dp(12));
        column.addView(controls,row(0));
        state=label("",compact?25:31,ink,true); state.setLetterSpacing(-.035f);
        state.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE); readout.addView(state,row(0));
        clock=label("",compact?42:58,ink,false); clock.setFontFeatureSettings("tnum");
        clock.setTypeface(Typeface.create("sans-serif-light",Typeface.NORMAL));
        clock.setLetterSpacing(-.04f); clock.setSingleLine();
        clock.setAutoSizeTextTypeUniformWithConfiguration(20,compact?42:58,1,android.util.TypedValue.COMPLEX_UNIT_SP);
        readout.addView(clock,row(0));
        detail=label("",compact?14:16,muted,false); detail.setMaxWidth(dp(360));
        detail.setPadding(dp(2),dp(8),dp(2),0); controls.addView(detail,new LinearLayout.LayoutParams(-2,-2));
        error=label("",15,stop,false); error.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        controls.addView(error,row(10));
        mode=new Switch(this);
        mode.setText("Continuous input");
        mode.setTextSize(compact?14:15);
        mode.setMinHeight(dp(48));
        mode.setSwitchPadding(dp(12));
        mode.setPaddingRelative(dp(12),0,dp(12),0);
        mode.setGravity(Gravity.CENTER_VERTICAL);
        mode.setVisibility(View.GONE);
        mode.setOnClickListener(v->{
            if(!MicService.recording && pendingUntil==0) {
                getPreferences(0).edit().putBoolean("continuous",mode.isChecked()).apply();
                syncListening();
            }
            render();
        });
        controls.addView(mode,new LinearLayout.LayoutParams(-2,-2));
        int diameter=dp(compact?56:64);
        primary=button(compact?17:18);
        primary.setPadding(dp(14),dp(6),dp(14),dp(6));
        primary.setCompoundDrawablePadding(dp(8)); primary.setOnClickListener(v->act());
        primary.setBackground(ripple(Color.TRANSPARENT,Color.BLACK,50));
        primary.setMaxLines(2);
        primary.setAutoSizeTextTypeUniformWithConfiguration(13,18,1,android.util.TypedValue.COMPLEX_UNIT_SP);
        enter=icon("Enter on PC",R.drawable.ic_enter);
        enter.setTooltipText("Press Enter on your PC");
        enter.setOnClickListener(v->{
            MicService service=MicService.instance;
            if(service!=null && pendingUntil==0) service.requestEnter();
            render();
        });
        actions=new RecorderRow(this,primary,enter,diameter,dp(12));
        signal.setButton(actions);
        int pairWidth=dp(228)+diameter+dp(12);
        LinearLayout.LayoutParams actionRow=new LinearLayout.LayoutParams(pairWidth,-2);
        actionGap=dp(compact?22:30); actionRow.topMargin=actionGap; controls.addView(actions,actionRow);

        scroll.setOnApplyWindowInsetsListener((v,insets)-> {
            signal.setNavigationInset(insets.getSystemWindowInsetBottom());
            int available=getResources().getDisplayMetrics().widthPixels-2*margin
                    -insets.getSystemWindowInsetLeft()-insets.getSystemWindowInsetRight();
            actionRow.width=Math.min(pairWidth,available);
            actions.setLayoutParams(actionRow);
            page.setPadding(insets.getSystemWindowInsetLeft(),insets.getSystemWindowInsetTop(),
                insets.getSystemWindowInsetRight(),0);
            controls.setPadding(margin,0,margin,Math.max(base+dp(12),insets.getSystemWindowInsetBottom()+dp(16)));
            return insets;
        });
        setContentView(scroll);
        applyColors();
    }
    void loadColors(RecorderTheme value) {
        theme=value;
        ink=value.ink; muted=value.muted; accent=value.accent;
        paper=value.paper; stop=value.stop;
    }
    void applyColors() {
        theme.systemBars(this);
        scroll.setBackgroundColor(theme.canvas);
        mark.setColorFilter(accent);
        name.setTextColor(ink);
        clock.setTextColor(ink);
        detail.setTextColor(muted);
        error.setTextColor(stop);
        themeButton.setContentDescription(theme.light?"Switch to dark mode":"Switch to light mode");
        themeButton.setImageResource(theme.light?R.drawable.ic_moon:R.drawable.ic_sun);
        themeButton.setColorFilter(ink);
        themeButton.setBackground(ripple(paper,ink,48));
        history.setColorFilter(ink);
        history.setBackground(ripple(paper,ink,48));
        enter.setBackground(ripple(Color.TRANSPARENT,ink,50));
        settings.setColorFilter(ink);
        settings.setBackground(ripple(paper,ink,48));
        styleSwitch(mode);
        signal.setLight(theme.light);
        lastRender="";
    }
    void styleSwitch(Switch mode) {
        int[][] states={{android.R.attr.state_checked},{}};
        mode.setTextColor(ink);
        mode.setThumbTintList(new ColorStateList(states,new int[]{accent,muted}));
        mode.setTrackTintList(new ColorStateList(states,new int[]{theme.light?0xff9acdb8:0xff2f6855,
                theme.light?0xffbdcad1:0xff3c4c54}));
    }
    Listening preferences() {
        MicService service=MicService.instance;
        Listening pc=service!=null && MicService.linked?service.applied:null;
        return (pc!=null?pc:Listening.DEFAULT).withOverrides(getPreferences(0));
    }
    void syncListening() {
        MicService service=MicService.instance;
        if(service!=null) service.syncListening(getPreferences(0));
        lastRender="";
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
        if(MicService.recording || pendingUntil!=0) return;
        if(!permitted()) { act(); return; }
        refreshDevices();
        Dialog dialog=new Dialog(this);
        picker=dialog;
        dialog.requestWindowFeature(Window.FEATURE_NO_TITLE);
        dialog.setOnDismissListener(d->{ if(picker==d) picker=null; });
        dialog.setCanceledOnTouchOutside(true);
        LinearLayout panel=new LinearLayout(this); panel.setOrientation(LinearLayout.VERTICAL);
        panel.setPadding(dp(20),dp(12),dp(20),dp(12)); panel.setBackground(plate(paper,26));
        LinearLayout heading=new LinearLayout(this); heading.setGravity(Gravity.CENTER_VERTICAL);
        TextView title=label("Devices",23,ink,true); title.setGravity(Gravity.START);
        heading.addView(title,new LinearLayout.LayoutParams(0,-2,1));
        ImageButton close=icon("Close",R.drawable.ic_close); close.setOnClickListener(v->dialog.dismiss());
        heading.addView(close,dp(48),dp(48)); panel.addView(heading,row(0));
        boolean active=MicService.instance!=null;
        String help=!enabled?"Turn on Bluetooth to find paired devices.":computers.isEmpty()?
            "Pair your PC in Bluetooth settings.":active?"Choosing another device closes this link.":"Choose your paired computer.";
        TextView intro=label(help,14,muted,false); intro.setGravity(Gravity.START);
        panel.addView(intro,row(2));
        ScrollView list=new ScrollView(this);
        LinearLayout items=new LinearLayout(this); items.setOrientation(LinearLayout.VERTICAL);
        list.addView(items);
        ArrayList<BluetoothDevice> snapshot=new ArrayList<>(computers);
        snapshot.sort(Comparator.comparing(d->!selected.equals(d.getAddress())));
        for(BluetoothDevice device:snapshot) {
            String address=device.getAddress();
            boolean chosen=address.equals(selected);
            LinearLayout item=new LinearLayout(this);
            item.setGravity(Gravity.CENTER_VERTICAL);
            item.setPadding(dp(14),dp(12),dp(14),dp(12));
            item.setFocusable(true);
            item.setBackground(ripple(chosen?theme.soft:theme.canvas,accent,15));
            LinearLayout text=new LinearLayout(this); text.setOrientation(LinearLayout.VERTICAL);
            TextView deviceName=label(name(device),16,chosen?accent:ink,true);
            deviceName.setGravity(Gravity.START); text.addView(deviceName,row(0));
            TextView identifier=label(address,13,muted,false); identifier.setGravity(Gravity.START);
            text.addView(identifier,row(2));
            item.addView(text,new LinearLayout.LayoutParams(0,-2,1));
            if(chosen) {
                ImageView check=new ImageView(this); check.setImageResource(R.drawable.ic_check);
                check.setColorFilter(accent); item.addView(check,dp(24),dp(24));
            }
            item.setSelected(chosen);
            item.setOnClickListener(v->{
                dialog.dismiss();
                if(chosen || MicService.recording || pendingUntil!=0) return;
                if(MicService.instance!=null) disconnect();
                selected=address; getPreferences(0).edit().putString("pc",selected).apply();
                localError=""; MicService.problem=""; render();
            });
            items.addView(item,row(8));
        }
        // Keep the footer reachable with long paired-device lists or landscape windows.
        LinearLayout.LayoutParams rows=row(6);
        rows.weight=1;
        panel.addView(list,rows);
        if(active) {
            Button end=button(16); end.setText("Disconnect");
            end.setTextColor(stop); end.setBackground(ripple(0x20ff958a,stop,18));
            end.setOnClickListener(v->{dialog.dismiss(); if(!MicService.recording) disconnect();});
            panel.addView(end,row(14));
        }
        Button settings=button(15); settings.setText("Bluetooth settings"); settings.setTextColor(accent);
        settings.setBackground(ripple(Color.TRANSPARENT,accent,18));
        settings.setOnClickListener(v->{dialog.dismiss(); pairing();}); panel.addView(settings,row(4));
        dialog.setContentView(panel);
        Window window=dialog.getWindow(); window.setBackgroundDrawable(new ColorDrawable(Color.TRANSPARENT));
        window.setGravity(Gravity.BOTTOM|Gravity.CENTER_HORIZONTAL);
        window.setDimAmount(.58f);
        dialog.show();
        int width=Math.min(dp(520),getResources().getDisplayMetrics().widthPixels-dp(24));
        window.setLayout(width,WindowManager.LayoutParams.WRAP_CONTENT);
        WindowManager.LayoutParams attrs=window.getAttributes(); attrs.y=dp(12); window.setAttributes(attrs);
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
                service.request(pendingStart,preferences().continuous);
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
        String status=MicService.status, problem=MicService.problem.isEmpty()?localError:MicService.problem;
        boolean busy=linked && !live && problem.isEmpty() && MicService.transcribing;
        PhonePalette colors=linked?MicService.palette:PhonePalette.DEFAULT;
        signal.sample(live,busy,colors,MicService.completedAt,linked && problem.isEmpty());
        boolean supported=linked && MicService.canContinuous;
        // The desktop may initiate a take in a different mode. Do not overwrite the phone preference.
        MicService service=MicService.instance;
        Listening pc=linked && service!=null?service.applied:null;
        boolean syncing=pc!=null && service.syncPending>0;
        boolean rejected=pc!=null && service.syncFailed && !syncing;
        boolean continuous=supported && (live?MicService.continuous:
                getPreferences(0).getBoolean("continuous",pc!=null && pc.continuous));
        if(live && !continuous) {
            long s=Math.max(0,now-MicService.startedAt)/1000;
            String elapsed=s<3600?String.format(Locale.ROOT,"%02d:%02d",s/60,s%60):
                    String.format(Locale.ROOT,"%d:%02d:%02d",s/3600,(s/60)%60,s%60);
            if(!elapsed.contentEquals(clock.getText())) clock.setText(elapsed);
        } else if(!busy && clock.length()>0) clock.setText("");
        long result=MicService.enterResult;
        boolean sent=linked && result>0 && now-result<650;
        boolean refused=linked && result<0 && now+result<3000;
        boolean showEnter=linked && MicService.canEnter && (!live || continuous);
        String key=Arrays.asList(supported,continuous,syncing,rejected,pc,showEnter,MicService.enterPending,sent,refused,active,linked,live,colors.record,colors.busy,permitted(),denied,enabled,computers.size(),selected,status,busy,problem,pendingUntil).toString();
        if(key.equals(lastRender)) return;
        lastRender=key;
        int hue=busy?colors.busy:colors.record;
        int tint=theme.light?PhonePalette.darkInk(hue):PhonePalette.readable(hue);
        String title,hint,action;
        int glyph=0;
        if(linked) {
            title=live?(continuous?"Listening":"Recording"):busy?"Transcribing…":"Ready to record";
            hint=status.startsWith("Select")?status:computer();
            if(!live && status.startsWith("Transcribed")) hint="Transcribed on "+computer();
            if(continuous && !busy && !status.startsWith("Select"))
                hint=live && MicService.enterPending?"Finishing before Enter…":"Pause to paste on your PC.";
            if(continuous && pc!=null && !busy && !MicService.enterPending && !status.startsWith("Select")) {
                if(pc.voice) hint="Voice Enter is on. Say “"+pc.phrase+"” between pauses.";
                else if(!live) hint="Voice Enter is off. Turn it on in Settings.";
                else hint="Pause to paste. Voice Enter is off.";
            }
            if(!live && !busy && syncing) hint="Syncing settings…";
            if(!live && !busy && rejected) problem="PC settings unchanged. Open Settings to retry.";
            action=live?(continuous?"Stop":"Stop & transcribe"):"Record";
            glyph=live?R.drawable.ic_stop:R.drawable.ic_mic;
        } else if(active) {
            title="Waiting for your PC";
            hint="In Murmur on "+computer()+", open Phone microphone and choose "+
                (BuildConfig.LAB?"Connect Lab + share history.":"Connect & use phone.");
            action="Cancel connection";
        } else if(!permitted()) {
            title=denied?"Allow access":"Phone microphone";
            hint=denied?"Microphone and nearby device access are needed. Open Permissions in app settings.":
                "Allow microphone and Bluetooth access to dictate on your PC. Your mic stays off until you record.";
            action=denied?"Open app settings":"Allow access";
        } else if(!enabled || computers.isEmpty()) {
            title=enabled?"Pair your PC":"Turn on Bluetooth";
            hint="Pair this phone with your PC in Bluetooth settings, then return here to connect.";
            action="Bluetooth settings";
        } else {
            title=selected.isEmpty()?"Choose your PC":"Connect to your PC";
            hint=selected.isEmpty()?"Select a paired computer to use with Murmur.":computer();
            action=selected.isEmpty()?"Choose computer":"Connect";
            glyph=R.drawable.ic_devices;
        }
        boolean locked=live || pendingUntil!=0;
        if((locked || busy) && picker!=null) picker.dismiss();
        settings.setEnabled(!locked && !busy);
        settings.setAlpha(locked || busy?.5f:1f);
        devices.setEnabled(!locked);
        devices.setColorFilter(live?muted:linked?tint:ink);
        devices.setBackground(ripple(linked&&!live?theme.soft:paper,ink,48));
        history.setEnabled(!locked && !busy); history.setAlpha(locked || busy?.5f:1f);
        boolean timed=clock.length()>0;
        clock.setVisibility(timed?View.VISIBLE:View.GONE);
        state.setTextSize(timed?18:getResources().getConfiguration().screenWidthDp<340?23:27);
        state.setTextColor(live || busy?tint:ink);
        if(!title.contentEquals(state.getText())) state.setText(title);
        detail.setText(refused?"Focus a PC text field and release modifier keys.":hint);
        if((mode.getVisibility()==View.VISIBLE)!=supported) {
            mode.setVisibility(supported?View.VISIBLE:View.GONE);
            LinearLayout.LayoutParams params=(LinearLayout.LayoutParams)actions.getLayoutParams();
            params.topMargin=supported?dp(8):actionGap;
            actions.setLayoutParams(params);
        }
        mode.setChecked(continuous);
        mode.setEnabled(!locked && !busy);
        actions.update(linked && MicService.canEnter,live && !continuous,paper);
        enter.setEnabled(showEnter && pendingUntil==0 && !MicService.transcribing && !MicService.enterPending);
        enter.setAlpha(!showEnter || enter.isEnabled() || pendingStart && pendingUntil!=0?1f:.45f);
        enter.setImageResource(sent?R.drawable.ic_check:R.drawable.ic_enter);
        enter.setColorFilter(sent?accent:refused?stop:ink);
        detail.setCompoundDrawablePadding(dp(8));
        Drawable dot=null;
        if(linked) {
            dot=plate(tint,8);
            dot.setBounds(0,0,dp(8),dp(8));
        }
        detail.setCompoundDrawablesRelative(dot,null,null,null);
        error.setText(problem); error.setVisibility(problem.isEmpty()?View.GONE:View.VISIBLE);
        primary.setEnabled(pendingUntil==0 && (live || (!syncing && !rejected)));
        primary.setAlpha(primary.isEnabled() || pendingUntil!=0?1f:.55f);
        primary.setText(pendingUntil==0?action:pendingStart?"Starting…":"Stopping…");
        int fg=0xff090d10;
        primary.setTextColor(fg);
        Drawable symbol=null;
        if(glyph!=0 && pendingUntil==0) {
            symbol=getDrawable(glyph).mutate(); symbol.setTint(fg);
        }
        primary.setCompoundDrawablesRelativeWithIntrinsicBounds(symbol,null,null,null);
    }
    final Runnable tick=new Runnable() { public void run() {
        if(!resumed) return;
        render(); handler.postDelayed(this,MicService.recording?SignalView.SAMPLE_MS:180);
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
