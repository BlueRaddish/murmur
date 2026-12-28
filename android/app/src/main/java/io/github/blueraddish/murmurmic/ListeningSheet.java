package io.github.blueraddish.murmurmic;

import android.app.Dialog;
import android.graphics.Color;
import android.graphics.drawable.ColorDrawable;
import android.text.InputType;
import android.view.Gravity;
import android.view.Window;
import android.view.WindowManager;
import android.view.inputmethod.EditorInfo;
import android.widget.Button;
import android.widget.EditText;
import android.widget.ImageButton;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.Switch;
import android.widget.TextView;

final class ListeningSheet extends Dialog {
    private final MainActivity host;
    private final LinearLayout panel;
    private final Listening profile;
    final Switch continuous, voice;
    final EditText phrase;
    final Button save;
    final TextView error;

    ListeningSheet(MainActivity host) {
        super(host);
        this.host=host;
        requestWindowFeature(Window.FEATURE_NO_TITLE);
        setCanceledOnTouchOutside(true);
        profile=host.preferences();
        int inset=host.dp(20);
        panel=new LinearLayout(host);
        panel.setOrientation(LinearLayout.VERTICAL);
        panel.setPadding(inset,host.dp(12),inset,inset);
        panel.setFocusableInTouchMode(true);
        LinearLayout heading=new LinearLayout(host);
        heading.setGravity(Gravity.CENTER_VERTICAL);
        TextView title=host.label("Settings",23,host.ink,true);
        title.setGravity(Gravity.START);
        heading.addView(title,new LinearLayout.LayoutParams(0,-2,1));
        ImageButton close=host.icon("Cancel",R.drawable.ic_close);
        close.setOnClickListener(v->dismiss());
        heading.addView(close,host.dp(48),host.dp(48));
        panel.addView(heading,host.row(0));

        continuous=toggle("Continuous input",profile.continuous);
        note("Pause to paste your words and keep listening.",0);
        voice=toggle("Voice Enter",profile.voice);
        note("Turn on both switches and save. Pause for 1.5 seconds before and after the phrase. Enter can send a message.",0);

        TextView label=note("Enter phrase",18);
        label.setTextColor(host.ink);
        phrase=new EditText(host);
        phrase.setId(android.view.View.generateViewId());
        label.setLabelFor(phrase.getId());
        phrase.setTextSize(16);
        phrase.setTextColor(host.ink);
        phrase.setBackground(host.plate(host.theme.canvas,14));
        phrase.setSingleLine(true);
        phrase.setInputType(InputType.TYPE_CLASS_TEXT|InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS);
        phrase.setImeOptions(EditorInfo.IME_ACTION_DONE|EditorInfo.IME_FLAG_NO_PERSONALIZED_LEARNING);
        phrase.setPadding(host.dp(14),host.dp(12),host.dp(14),host.dp(12));
        phrase.setMinHeight(host.dp(50));
        phrase.setText(profile.phrase);
        panel.addView(phrase,host.row(6));
        error=note("Use up to 80 characters, including a letter or number.",6);
        error.setTextColor(host.stop);
        error.setVisibility(android.view.View.GONE);
        error.setAccessibilityLiveRegion(android.view.View.ACCESSIBILITY_LIVE_REGION_POLITE);

        MicService service=MicService.instance;
        boolean supported=MicService.linked && service!=null && service.applied!=null;
        if(!MicService.linked) note("These settings will sync when you connect.",14);
        else if(!supported) note("Update Murmur on your PC to sync Voice Enter.",14);
        save=host.button(16);
        save.setText(supported && service.syncFailed?"Retry sync":"Save");
        save.setTextColor(host.theme.onAccent);
        save.setBackground(host.ripple(host.accent,host.theme.onAccent,26));
        save.setOnClickListener(v->commit());
        panel.addView(save,host.row(18));

        ScrollView view=new ScrollView(host);
        view.setBackground(host.plate(host.paper,26));
        view.addView(panel);
        setContentView(view);
        Window window=getWindow();
        window.setBackgroundDrawable(new ColorDrawable(Color.TRANSPARENT));
        window.setDimAmount(.58f);
        window.setGravity(Gravity.BOTTOM|Gravity.CENTER_HORIZONTAL);
        window.setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_ADJUST_RESIZE |
                WindowManager.LayoutParams.SOFT_INPUT_STATE_ALWAYS_HIDDEN);
    }

    private Switch toggle(String label,boolean checked) {
        Switch toggle=new Switch(host);
        host.styleSwitch(toggle);
        toggle.setText(label);
        toggle.setTextSize(17);
        toggle.setMinHeight(host.dp(48));
        toggle.setSwitchPadding(host.dp(10));
        toggle.setChecked(checked);
        panel.addView(toggle,host.row(8));
        return toggle;
    }

    private TextView note(String message,int gap) {
        TextView note=host.label(message,14,host.muted,false);
        note.setGravity(Gravity.START);
        panel.addView(note,host.row(gap));
        return note;
    }

    void open() {
        if(MicService.recording || MicService.transcribing || host.pendingUntil!=0) return;
        host.picker=this;
        setOnDismissListener(d->{ if(host.picker==this) host.picker=null; });
        show();
        int width=Math.min(host.dp(480),host.getResources().getDisplayMetrics().widthPixels-host.dp(24));
        WindowManager.LayoutParams attrs=getWindow().getAttributes();
        attrs.y=host.dp(12);
        attrs.width=width;
        attrs.height=WindowManager.LayoutParams.WRAP_CONTENT;
        getWindow().setAttributes(attrs);
    }

    private void commit() {
        if(MicService.recording || MicService.transcribing || host.pendingUntil!=0) return;
        String text=Listening.normalize(phrase.getText().toString());
        if(!Listening.valid(text)) {
            voice.setChecked(false);
            error.setVisibility(android.view.View.VISIBLE);
            phrase.requestFocus();
            return;
        }
        new Listening(continuous.isChecked(),voice.isChecked(),text).save(host.getPreferences(0));
        host.syncListening();
        dismiss();
        host.render();
    }
}
