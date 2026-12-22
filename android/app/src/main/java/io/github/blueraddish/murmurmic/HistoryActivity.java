package io.github.blueraddish.murmurmic;

import android.app.Activity;
import android.content.res.ColorStateList;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.RippleDrawable;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.text.TextUtils;
import android.view.Gravity;
import android.view.MotionEvent;
import android.view.View;
import android.view.ViewConfiguration;
import android.view.ViewGroup;
import android.view.WindowManager;
import android.widget.*;
import java.text.DateFormat;
import java.util.*;
import org.json.*;

/** Session-only history. Only the PC resolves a row's ID into the original text to paste. */
public final class HistoryActivity extends Activity {
    private final Handler main=new Handler(Looper.getMainLooper());
    private final ArrayList<JSONObject> rows=new ArrayList<>();
    private LinearLayout root,body;
    private TextView title,notice;
    private Button refresh,moreButton,openButton;
    private ListView list;
    private BaseAdapter adapter;
    private int ink,muted,paper,accent,soft,onAccent;
    private Wire link;
    private String request,action,selected;
    private int nextOffset,firstRow,rowTop;
    private long deadline;
    private boolean samples,details,more;
    private String pendingTap,secondTap;
    private boolean scrolling;
    private int detailOffset;
    private StringBuilder transcript;
    private JSONObject firstChunk;

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        RecorderTheme theme=new RecorderTheme(this);
        ink=theme.ink; muted=theme.muted; paper=theme.paper;
        accent=theme.accent; soft=theme.soft; onAccent=theme.onAccent;
        // The root handles insets and paints behind the transparent system bars.
        if(android.os.Build.VERSION.SDK_INT>=30) getWindow().setDecorFitsSystemWindows(false);
        else getWindow().getDecorView().setSystemUiVisibility(View.SYSTEM_UI_FLAG_LAYOUT_STABLE |
            View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN | View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION);
        root=column();
        root.setBackgroundColor(theme.canvas);
        root.setSaveFromParentEnabled(false);
        root.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO_EXCLUDE_DESCENDANTS);
        int side=Math.max(dp(20),(getResources().getDisplayMetrics().widthPixels-dp(560))/2);
        root.setPadding(side,dp(12),side,dp(16));
        root.setOnApplyWindowInsetsListener((v,i)->{
            root.setPadding(side+i.getSystemWindowInsetLeft(),dp(12)+i.getSystemWindowInsetTop(),
                    side+i.getSystemWindowInsetRight(),dp(16)+i.getSystemWindowInsetBottom());
            return i;
        });
        LinearLayout head=new LinearLayout(this);
        head.setGravity(Gravity.CENTER_VERTICAL);
        Button back=button("‹",false,v->onBackPressed());
        back.setTextSize(30); back.setPadding(0,0,0,dp(4));
        back.setContentDescription("Go back");
        head.addView(back,dp(48),dp(48));
        title=label("History",23,ink,true);
        title.setPadding(dp(12),0,dp(4),0);
        head.addView(title,new LinearLayout.LayoutParams(0,-2,1));
        refresh=button("Refresh",false,v->{
            if(samples) disconnected("Connect to your PC");
            else load();
        });
        head.addView(refresh);
        root.addView(head,row(0));
        notice=label("",14,muted,false);
        notice.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        root.addView(notice,row(14));
        body=column();
        root.addView(body,new LinearLayout.LayoutParams(-1,0,1));
        setContentView(root);
        theme.systemBars(this);
        load();
    }

    private int dp(int value) { return Math.round(value*getResources().getDisplayMetrics().density); }
    private LinearLayout column() {
        LinearLayout view=new LinearLayout(this);
        view.setOrientation(LinearLayout.VERTICAL);
        return view;
    }
    private LinearLayout.LayoutParams row(int gap) {
        LinearLayout.LayoutParams p=new LinearLayout.LayoutParams(-1,-2);
        p.topMargin=dp(gap); return p;
    }
    private TextView label(String text,int size,int color,boolean medium) {
        TextView t=new TextView(this);
        t.setText(text); t.setTextSize(size); t.setTextColor(color); t.setLineSpacing(dp(2),1);
        if(medium) t.setTypeface(Typeface.create("sans-serif-medium",Typeface.NORMAL));
        return t;
    }
    private RippleDrawable surface(int color) {
        GradientDrawable shape=new GradientDrawable();
        shape.setColor(color); shape.setCornerRadius(dp(18));
        return new RippleDrawable(ColorStateList.valueOf(0x2876b698),shape,null);
    }
    private Button button(String text,boolean filled,View.OnClickListener listener) {
        Button b=new Button(this);
        b.setAllCaps(false); b.setText(text); b.setTextSize(15); b.setMinWidth(0);
        b.setStateListAnimator(null); b.setTextColor(filled?onAccent:accent);
        b.setBackground(surface(filled?accent:soft)); b.setMinHeight(dp(filled?56:48));
        b.setPadding(dp(14),dp(10),dp(14),dp(10)); b.setOnClickListener(listener);
        return b;
    }
    private String date(JSONObject item) {
        Date d=new Date((long)(item.optDouble("t",0)*1000));
        return DateFormat.getDateInstance(DateFormat.MEDIUM).format(d)+"   ·   "+
                android.text.format.DateFormat.getTimeFormat(this).format(d);
    }
    private void info(String message) {
        notice.setText(message);
        notice.setVisibility(message.isEmpty()?View.GONE:View.VISIBLE);
    }
    private String listHint() {
        if(samples) return "Sample history  ·  Offline preview";
        return MicService.canPaste?"Tap to paste on your PC. Double-tap to read.":"Tap a transcript to read it.";
    }
    private void cancelTap() {
        main.removeCallbacks(paste);
        pendingTap=secondTap=null;
    }
    // Cancel at the start of a second gesture, not when the second UP arrives.
    // Even a slow release or a drag across another row must block the first paste.
    @Override public boolean dispatchTouchEvent(MotionEvent event) {
        switch(event.getActionMasked()) {
            case MotionEvent.ACTION_DOWN:
                String previous=pendingTap;
                cancelTap();
                secondTap=previous;
                break;
            case MotionEvent.ACTION_POINTER_DOWN:
            case MotionEvent.ACTION_CANCEL:
                cancelTap();
                break;
        }
        return super.dispatchTouchEvent(event);
    }
    private final Runnable paste=()->{
        String id=pendingTap;
        cancelTap();
        if(id==null || samples || details || request!=null || scrolling || !hasWindowFocus()
                || isFinishing() || MicService.recording || !MicService.canPaste
                || link==null || link!=MicService.libraryLink()) return;
        query("paste",id);
    };
    private void choose(JSONObject entry,boolean read) {
        String id=entry.optString("id");
        boolean twice=id.equals(secondTap) || id.equals(pendingTap);
        cancelTap();
        if(details || request!=null || isFinishing() || !hasWindowFocus() || scrolling
                || MicService.recording || !rows.contains(entry)) return;
        if(samples) showDetail(entry);
        else if(read || twice || !MicService.canPaste) query("detail",id);
        else {
            pendingTap=id;
            main.postDelayed(paste,ViewConfiguration.getDoubleTapTimeout());
        }
    }
    private void cancel() {
        MicService service=MicService.instance;
        if(service!=null && request!=null) service.cancelLibrary(request);
        request=null;
    }
    private void reset() {
        cancelTap();
        cancel();
        body.removeAllViews(); rows.clear(); list=null; adapter=null; openButton=null;
        selected=null; link=null; samples=false; details=false; more=false;
        scrolling=false; transcript=null; firstChunk=null;
        firstRow=rowTop=nextOffset=0;
        title.setText("History"); refresh.setText("Refresh"); refresh.setEnabled(true);
        refresh.setVisibility(View.VISIBLE);
    }
    private void disconnected(String message) {
        reset();
        info("");
        boolean connected=MicService.libraryLink()!=null;
        refresh.setText(connected?"Show history":"Check link");
        ScrollView scroll=new ScrollView(this);
        scroll.setFillViewport(true);
        LinearLayout empty=column(); empty.setGravity(Gravity.CENTER_VERTICAL);
        empty.addView(label(BuildConfig.LAB?"MURMUR LAB":"MURMUR MIC",12,accent,true),row(12));
        empty.addView(label(message,27,ink,true),row(8));
        String help="On your PC, open Phone microphone. "+
                (MicService.linked?"Select Use PC microphone to disconnect first. ":"")+
                (BuildConfig.LAB?"Choose Connect Lab + share history.":
                 "Check Share transcription history and choose Connect & use phone.");
        empty.addView(label(connected?"Tap Show history to load your PC’s recent transcriptions again.":help,16,muted,false),row(12));
        empty.addView(button("Back to recorder",true,v->finish()),row(26));
        if(BuildConfig.LAB && !connected) empty.addView(button("Preview sample history",false,v->preview()),row(10));
        scroll.addView(empty);
        body.addView(scroll,new LinearLayout.LayoutParams(-1,-1));
    }
    private void load() {
        reset();
        link=MicService.libraryLink();
        if(link==null) { disconnected(MicService.linked?"Share history from your PC":"Connect to your PC"); return; }
        // Keep real dictations out of recent-app previews and system captures.
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        showList();
        query("list",null);
    }
    private void showList() {
        boolean restore=details;
        details=false; openButton=null;
        title.setText("History");
        refresh.setVisibility(View.VISIBLE);
        refresh.setText(samples?"Exit preview":"Refresh");
        body.removeAllViews();
        info(listHint());
        if(list==null) {
            list=new ListView(this);
            list.setDivider(null); list.setDividerHeight(dp(10)); list.setPadding(0,dp(14),0,dp(8));
            list.setClipToPadding(false); list.setSaveEnabled(false);
            list.setItemsCanFocus(true);
            list.setOnScrollListener(new AbsListView.OnScrollListener() {
                public void onScroll(AbsListView view,int first,int visible,int total) {}
                public void onScrollStateChanged(AbsListView view,int state) {
                    scrolling=state!=SCROLL_STATE_IDLE;
                    if(scrolling) cancelTap();
                }
            });
            moreButton=button("Load earlier",false,v->query("list",null));
            LinearLayout footer=column(); footer.addView(moreButton,row(4));
            list.addFooterView(footer,null,false);
            adapter=new BaseAdapter() {
                public int getCount() { return rows.size(); }
                public JSONObject getItem(int index) { return rows.get(index); }
                public long getItemId(int index) { return index; }
                public View getView(int index,View old,ViewGroup parent) {
                    LinearLayout card=(LinearLayout)old;
                    if(card==null) {
                        card=column(); card.setBackground(surface(paper));
                        card.setPadding(dp(16),dp(8),dp(16),dp(16));
                        LinearLayout line=new LinearLayout(HistoryActivity.this);
                        line.setGravity(Gravity.CENTER_VERTICAL);
                        line.addView(label("",13,muted,false),new LinearLayout.LayoutParams(0,-2,1));
                        Button read=button("Read",false,v->choose((JSONObject)v.getTag(),true));
                        read.setTextSize(14); read.setPadding(dp(12),0,dp(12),0);
                        line.addView(read);
                        card.addView(line,row(0));
                        TextView excerpt=label("",17,ink,false);
                        excerpt.setMaxLines(3); excerpt.setEllipsize(TextUtils.TruncateAt.END);
                        card.addView(excerpt,row(6));
                        if(BuildConfig.LAB) card.addView(label("✦  Promptify draft",13,accent,true),row(10));
                        card.setOnClickListener(v->choose((JSONObject)v.getTag(),false));
                    }
                    JSONObject entry=getItem(index);
                    card.setTag(entry);
                    LinearLayout line=(LinearLayout)card.getChildAt(0);
                    ((TextView)line.getChildAt(0)).setText(date(entry));
                    line.getChildAt(1).setTag(entry);
                    line.getChildAt(1).setContentDescription("Read full transcript, "+date(entry));
                    ((TextView)card.getChildAt(1)).setText(entry.optString("text"));
                    if(BuildConfig.LAB) card.getChildAt(2).setVisibility(entry.optBoolean("drafted")?View.VISIBLE:View.GONE);
                    return card;
                }
            };
            list.setAdapter(adapter);
        }
        moreButton.setVisibility(more?View.VISIBLE:View.GONE);
        body.addView(list,new LinearLayout.LayoutParams(-1,-1));
        if(restore) list.setSelectionFromTop(firstRow,rowTop);
    }
    private void showDetail(JSONObject item) {
        firstRow=list.getFirstVisiblePosition();
        rowTop=list.getChildCount()==0?0:list.getChildAt(0).getTop()-list.getPaddingTop();
        details=true; selected=item.optString("id");
        body.removeAllViews();
        title.setText("Transcript");
        refresh.setVisibility(View.GONE);
        info((samples?"Sample  ·  ":"")+date(item));
        ScrollView scroll=new ScrollView(this);
        LinearLayout content=column();
        content.addView(label(item.optString("text"),18,ink,false),row(18));
        JSONArray drafts=BuildConfig.LAB?item.optJSONArray("prompts"):null;
        int count=drafts==null?0:drafts.length();
        for(int i=0;i<count;i++) {
            LinearLayout card=column(); card.setPadding(dp(18),dp(16),dp(18),dp(18));
            card.setBackground(surface(paper));
            card.addView(label("✦  Promptify"+(count>1?"   "+(i+1)+" / "+count:""),15,accent,true),row(0));
            card.addView(label(drafts.optString(i),17,ink,false),row(10));
            content.addView(card,row(i==0?24:12));
        }
        if(item.optBoolean("prompts_truncated") || (detailOffset==0 && item.optBoolean("truncated")))
            content.addView(label("Showing part of this entry. Open it on your PC for the full text.",15,muted,false),row(16));
        else if(BuildConfig.LAB && count==0)
            content.addView(label("No saved Promptify draft for this transcript.",15,muted,false),row(20));
        content.setPadding(0,0,0,dp(18)); scroll.addView(content);
        body.addView(scroll,new LinearLayout.LayoutParams(-1,0,1));
        if(BuildConfig.LAB && !samples) {
            openButton=button("Open Promptify on PC",true,v->query("open",selected));
            body.addView(openButton,row(10));
        }
        body.addView(button("Back to history",false,v->onBackPressed()),row(8));
    }

    private void query(String kind,String id) {
        query(kind,id,"list".equals(kind)?nextOffset:0);
    }
    private void query(String kind,String id,int offset) {
        cancelTap();
        if(request!=null || samples) return;
        if("open".equals(kind) && !BuildConfig.LAB) return;
        if("paste".equals(kind) && !MicService.canPaste) return;
        if(offset==0 && "detail".equals(kind)) {
            transcript=new StringBuilder();
            firstChunk=null;
        }
        detailOffset=offset;
        MicService service=MicService.instance;
        if(service==null || link==null || link!=MicService.libraryLink()) {
            disconnected("Link closed"); return;
        }
        action=kind; selected=id;
        request=UUID.randomUUID().toString();
        deadline=SystemClock.elapsedRealtime()+10000;
        if(!service.queryLibrary(link,request,kind,offset,id)) {
            disconnected("Reconnect to your PC"); return;
        }
        info("open".equals(kind)?"Opening Promptify on your PC…":
                "paste".equals(kind)?"Pasting on your PC…":"Loading from your PC…");
        refresh.setEnabled(false); moreButton.setEnabled(false);
        if(openButton!=null) openButton.setEnabled(false);
    }
    private void finishQuery(String message) {
        cancel();
        refresh.setEnabled(true); moreButton.setEnabled(true);
        if(openButton!=null) openButton.setEnabled(true);
        info(message);
    }
    private void receiveDetail(JSONObject reply) {
        if(firstChunk==null) firstChunk=reply;
        String part=reply.optString("text","");
        transcript.append(part);
        if(reply.has("next") && !reply.isNull("next")) {
            int next=reply.optInt("next",-1);
            if(next<=detailOffset || part.isEmpty()) {
                info("Could not load the full transcript. Tap Read to try again.");
                return;
            }
            query("detail",selected,next);
            return;
        }
        try {
            firstChunk.put("text",transcript.toString());
            showDetail(firstChunk);
        } catch(JSONException malformed) {
            info("Could not read this transcript. Try refreshing history.");
        } finally {
            firstChunk=null;
            transcript=null;
        }
    }
    private void receive(JSONObject reply) {
        finishQuery("");
        if(!action.equals(reply.optString("action"))) { info("Unexpected reply. Please try again."); return; }
        if(!reply.optString("error").isEmpty()) { info(reply.optString("error")); return; }
        if("list".equals(action)) {
            JSONArray entries=reply.optJSONArray("items");
            if(entries==null) { info("Could not read history. Tap Refresh to retry."); return; }
            HashSet<String> ids=new HashSet<>();
            for(JSONObject item:rows) ids.add(item.optString("id"));
            for(int i=0;i<entries.length();i++) {
                JSONObject item=entries.optJSONObject(i);
                if(item!=null && !item.optString("id").isEmpty() && ids.add(item.optString("id"))) rows.add(item);
            }
            nextOffset+=entries.length();
            more=entries.length()>0 && reply.optBoolean("more");
            moreButton.setVisibility(more?View.VISIBLE:View.GONE);
            adapter.notifyDataSetChanged();
            info(rows.isEmpty()?"No recent transcriptions. Record on your PC or phone, then tap Refresh.":listHint());
        } else if(!selected.equals(reply.optString("id"))) {
            info("This entry changed. Refresh history and try again.");
        } else if("detail".equals(action)) receiveDetail(reply);
        else if("paste".equals(action)) info(reply.optBoolean("pasted")?
                "Pasted on your PC.":"Could not paste. Focus a text field on your PC and try again.");
        else info(reply.optBoolean("opened")?"Promptify opened on your PC.":"Could not open Promptify. Try again.");
    }
    private final Runnable poll=new Runnable() {
        @Override public void run() {
            if(MicService.recording) { cancelTap(); finish(); return; }
            if(link!=null) {
                MicService service=MicService.instance;
                if(service==null || link!=MicService.libraryLink()) disconnected("Link closed");
                else if(request!=null) {
                    JSONObject reply=service.pollLibrary(link,request);
                    if(reply!=null) receive(reply);
                    else if(SystemClock.elapsedRealtime()>=deadline)
                        finishQuery("paste".equals(action)?"No confirmation. Check the PC before pasting again.":
                                "Your PC didn’t respond. Check Murmur and try again.");
                }
            }
            main.postDelayed(this,request==null?150:40);
        }
    };
    @Override protected void onStart() { super.onStart(); main.post(poll); }
    @Override public void onWindowFocusChanged(boolean focused) {
        super.onWindowFocusChanged(focused);
        if(!focused) cancelTap();
    }
    @Override protected void onPause() {
        cancelTap();
        super.onPause();
    }
    @Override protected void onStop() {
        main.removeCallbacks(poll);
        if(link!=null) disconnected("History hidden");
        super.onStop();
    }
    @Override public void onBackPressed() {
        cancelTap();
        if(details) { cancel(); refresh.setEnabled(true); moreButton.setEnabled(true); showList(); }
        else if(samples) disconnected("Connect to your PC");
        else super.onBackPressed();
    }

    // Only reachable via an explicit tap while disconnected. No phone or PC data.
    private void preview() {
        reset(); samples=true;
        String[][] examples={
            {"Plan a two-day trip to the coast. We’ll leave Friday after work and want to fit in a short hike before lunch on Saturday.",
             "Plan a two-day coastal trip starting Friday after work. Include a short Saturday morning hike, lunch nearby, and a rainy-day alternative."},
            {"Send the revised agenda to the team before our call, and ask everyone to bring one question."},
            {"Turn the project notes into a weekly update. Keep it short and make the open decisions easy to spot.",
             "Write a concise weekly update from my project notes. Group it into progress, decisions needed, and next steps. Flag missing owners."},
            {"Try a darker recording screen with the controls closer to my thumb."},
            {"Remember to check the microphone after switching headphones."},
            {"List three ways to organize the reading notes by topic instead of by date."}
        };
        long now=System.currentTimeMillis()/1000;
        try {
            for(int i=0;i<examples.length;i++) {
                String[] example=examples[i];
                JSONArray prompts=new JSONArray();
                if(example.length>1) prompts.put(example[1]);
                rows.add(new JSONObject().put("id","sample"+i).put("t",now-300-i*12600L)
                        .put("text",example[0]).put("drafted",example.length>1).put("prompts",prompts));
            }
        } catch(JSONException impossible) { throw new AssertionError(impossible); }
        showList();
    }
}
