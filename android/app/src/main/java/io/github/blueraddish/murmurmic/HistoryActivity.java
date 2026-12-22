package io.github.blueraddish.murmurmic;

import android.app.Activity;
import android.content.res.ColorStateList;
import android.graphics.Rect;
import android.graphics.Typeface;
import android.graphics.drawable.ColorDrawable;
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
import android.view.WindowInsets;
import android.view.WindowManager;
import android.view.accessibility.AccessibilityNodeInfo;
import android.widget.*;
import java.util.*;
import org.json.*;

/** Session-only history. Only the PC resolves a row's ID into the original text to paste. */
public final class HistoryActivity extends Activity {
    private final Handler main=new Handler(Looper.getMainLooper());
    private final ArrayList<JSONObject> rows=new ArrayList<>();
    private LinearLayout root,body;
    private TextView title,notice;
    private Button openButton;
    private ImageButton enter;
    private final Rect enterBounds=new Rect();
    private long enterAfterPasteUntil;
    private ListView list;
    private BaseAdapter adapter;
    private int ink,muted,paper,accent,soft,onAccent,stop;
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
        accent=theme.accent; stop=theme.stop; soft=theme.soft; onAccent=theme.onAccent;
        // The root handles insets and paints behind the transparent system bars.
        if(android.os.Build.VERSION.SDK_INT>=30) getWindow().setDecorFitsSystemWindows(false);
        else getWindow().getDecorView().setSystemUiVisibility(View.SYSTEM_UI_FLAG_LAYOUT_STABLE |
            View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN | View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION);
        root=column();
        root.setBackgroundColor(theme.canvas);
        root.setSaveFromParentEnabled(false);
        root.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO_EXCLUDE_DESCENDANTS);
        int side=Math.max(dp(20),(getResources().getDisplayMetrics().widthPixels-dp(560))/2);
        // Leave room for a 48dp button bar even before the first insets arrive.
        int clearance=dp(28);
        int minBottom=clearance+(getResources().getConfiguration().orientation==
                android.content.res.Configuration.ORIENTATION_PORTRAIT?dp(48):0);
        root.setPadding(side,dp(12),side,minBottom);
        root.setOnApplyWindowInsetsListener((v,i)->{
            // Keep the footer still when the navigation bar hides and reappears.
            int nav=android.os.Build.VERSION.SDK_INT>=30
                    ?i.getInsetsIgnoringVisibility(WindowInsets.Type.navigationBars()).bottom
                    :i.getStableInsetBottom();
            int bottom=Math.max(nav,i.getSystemWindowInsetBottom());
            root.setPadding(side+i.getSystemWindowInsetLeft(),dp(12)+i.getSystemWindowInsetTop(),
                    side+i.getSystemWindowInsetRight(),Math.max(minBottom,bottom+clearance));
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
        root.addView(head,row(0));
        notice=label("",14,muted,false);
        notice.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        root.addView(notice,row(14));
        body=column();
        root.addView(body,new LinearLayout.LayoutParams(-1,0,1));
        LinearLayout footer=new LinearLayout(this);
        footer.setGravity(Gravity.END|Gravity.CENTER_VERTICAL);
        root.addView(footer,row(8));
        openButton=button("Open Promptify on PC",true,v->query("open",selected));
        openButton.setVisibility(View.GONE);
        LinearLayout.LayoutParams prompt=new LinearLayout.LayoutParams(0,-2,1);
        footer.addView(openButton,prompt);
        enter=new ImageButton(this);
        enter.setContentDescription("Enter on PC");
        enter.setTooltipText("Press Enter on your PC");
        GradientDrawable circle=new GradientDrawable();
        circle.setShape(GradientDrawable.OVAL);
        circle.setColor(paper);
        enter.setBackground(new RippleDrawable(ColorStateList.valueOf(0x2876b698),circle,null));
        enter.setOnClickListener(v->pressEnter());
        LinearLayout.LayoutParams key=new LinearLayout.LayoutParams(dp(56),dp(56));
        key.setMarginStart(dp(10));
        footer.addView(enter,key);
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
    private void info(String message) {
        notice.setText(message);
        notice.setVisibility(message.isEmpty()?View.GONE:View.VISIBLE);
    }
    private boolean canEnter() {
        return link!=null && link==MicService.libraryLink() && MicService.canEnter &&
                !MicService.recording && !MicService.transcribing && !MicService.enterPending &&
                hasWindowFocus() && !isFinishing();
    }
    private void updateEnter() {
        boolean visible=link!=null && MicService.canEnter;
        enter.setVisibility(visible?View.VISIBLE:View.GONE);
        if(!visible) return;
        enter.setEnabled(canEnter() && enterAfterPasteUntil==0);
        enter.setAlpha(enter.isEnabled()?1f:.45f);
        long result=MicService.enterResult,now=SystemClock.elapsedRealtime();
        boolean sent=result>0 && now-result<650;
        boolean refused=result<0 && now+result<3000;
        enter.setImageResource(sent?R.drawable.ic_check:R.drawable.ic_enter);
        enter.setColorFilter(sent?accent:refused?stop:ink);
    }
    private void pressEnter() {
        if(!canEnter() || enterAfterPasteUntil!=0) return;
        // An explicit Enter during the double-tap window confirms the single tap.
        if(pendingTap!=null) {
            paste.run();
            if(request==null) return;
        }
        if(request!=null && "paste".equals(action)) {
            enterAfterPasteUntil=SystemClock.elapsedRealtime()+1500;
        } else {
            MicService.instance.requestEnter();
        }
        updateEnter();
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
                if(enter.getGlobalVisibleRect(enterBounds) &&
                        enterBounds.contains((int)event.getRawX(),(int)event.getRawY())) break;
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
        if(details || isFinishing() || !hasWindowFocus() || scrolling
                || MicService.recording || !rows.contains(entry)) return;
        if(request!=null) {
            // A background page can be retried after the user's explicit action.
            if(!"list".equals(action)) return;
            cancel();
            more=true;
        }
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
        enterAfterPasteUntil=0;
    }
    private void reset() {
        cancelTap();
        cancel();
        body.removeAllViews(); rows.clear(); list=null; adapter=null;
        openButton.setVisibility(View.GONE);
        enter.setVisibility(View.GONE);
        selected=null; link=null; samples=false; details=false; more=false;
        scrolling=false; transcript=null; firstChunk=null;
        firstRow=rowTop=nextOffset=0;
        title.setText("History");
    }
    private void disconnected(String message) {
        reset();
        info("");
        boolean connected=MicService.libraryLink()!=null;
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
        empty.addView(button(connected?"Show history":"Check link",true,v->load()),row(26));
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
        details=false; scrolling=false;
        openButton.setVisibility(View.GONE);
        updateEnter();
        title.setText(samples?"Sample history":"History");
        body.removeAllViews();
        info("");
        if(list==null) {
            list=new ListView(this);
            list.setDivider(null); list.setPadding(0,dp(12),0,dp(8));
            list.setClipToPadding(false); list.setSaveEnabled(false);
            list.setItemsCanFocus(true);
            list.setOnScrollListener(new AbsListView.OnScrollListener() {
                public void onScroll(AbsListView view,int first,int visible,int total) {}
                public void onScrollStateChanged(AbsListView view,int state) {
                    scrolling=state!=SCROLL_STATE_IDLE;
                    if(scrolling) cancelTap();
                }
            });
            adapter=new BaseAdapter() {
                public int getCount() { return rows.size(); }
                public JSONObject getItem(int index) { return rows.get(index); }
                public long getItemId(int index) { return index; }
                public View getView(int index,View old,ViewGroup parent) {
                    TextView line=(TextView)old;
                    if(line==null) {
                        line=label("",17,ink,false);
                        line.setSingleLine(true);
                        line.setEllipsize(TextUtils.TruncateAt.END);
                        line.setGravity(Gravity.START|Gravity.CENTER_VERTICAL);
                        line.setMinHeight(dp(48));
                        line.setBackground(new RippleDrawable(ColorStateList.valueOf(0x2876b698),
                                null,new ColorDrawable(0xffffffff)));
                        line.setOnClickListener(v->choose((JSONObject)v.getTag(),false));
                        line.setOnLongClickListener(v->{ choose((JSONObject)v.getTag(),true); return true; });
                        line.setAccessibilityDelegate(new View.AccessibilityDelegate() {
                            @Override public void onInitializeAccessibilityNodeInfo(View v,AccessibilityNodeInfo node) {
                                super.onInitializeAccessibilityNodeInfo(v,node);
                                if(!samples && MicService.canPaste) {
                                    node.addAction(new AccessibilityNodeInfo.AccessibilityAction(
                                            AccessibilityNodeInfo.ACTION_CLICK,"Paste on PC"));
                                    node.addAction(new AccessibilityNodeInfo.AccessibilityAction(
                                            AccessibilityNodeInfo.ACTION_LONG_CLICK,"Read full transcript"));
                                }
                            }
                        });
                    }
                    JSONObject entry=getItem(index);
                    line.setTag(entry);
                    line.setText(entry.optString("text"));
                    return line;
                }
            };
            list.setAdapter(adapter);
        }
        body.addView(list,new LinearLayout.LayoutParams(-1,-1));
        if(restore) list.setSelectionFromTop(firstRow,rowTop);
    }
    private void showDetail(JSONObject item) {
        firstRow=list.getFirstVisiblePosition();
        rowTop=list.getChildCount()==0?0:list.getChildAt(0).getTop()-list.getPaddingTop();
        details=true; selected=item.optString("id");
        body.removeAllViews();
        title.setText(samples?"Sample transcript":"Transcript");
        info("");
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
        openButton.setVisibility(BuildConfig.LAB && !samples?View.VISIBLE:View.GONE);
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
        if(rows.isEmpty()) info("Loading from your PC…");
        openButton.setEnabled(false);
    }
    private void finishQuery(String message) {
        cancel();
        openButton.setEnabled(true);
        info(message);
    }
    private void receiveDetail(JSONObject reply) {
        if(firstChunk==null) firstChunk=reply;
        String part=reply.optString("text","");
        transcript.append(part);
        if(reply.has("next") && !reply.isNull("next")) {
            int next=reply.optInt("next",-1);
            if(next<=detailOffset || part.isEmpty()) {
                info("Could not load the full transcript. Please try again.");
                return;
            }
            query("detail",selected,next);
            return;
        }
        try {
            firstChunk.put("text",transcript.toString());
            showDetail(firstChunk);
        } catch(JSONException malformed) {
            info("Could not read this transcript. Please try again.");
        } finally {
            firstChunk=null;
            transcript=null;
        }
    }
    private void receive(JSONObject reply) {
        long sendUntil=enterAfterPasteUntil;
        finishQuery("");
        if(!action.equals(reply.optString("action"))) { info("Unexpected reply. Please try again."); return; }
        if(!reply.optString("error").isEmpty()) { info(reply.optString("error")); return; }
        if("list".equals(action)) {
            JSONArray entries=reply.optJSONArray("items");
            if(entries==null) { info("Could not read history. Reopen history to retry."); return; }
            HashSet<String> ids=new HashSet<>();
            for(JSONObject item:rows) ids.add(item.optString("id"));
            for(int i=0;i<entries.length();i++) {
                JSONObject item=entries.optJSONObject(i);
                if(item!=null && !item.optString("id").isEmpty() && ids.add(item.optString("id"))) rows.add(item);
            }
            nextOffset+=entries.length();
            more=entries.length()>0 && reply.optBoolean("more");
            adapter.notifyDataSetChanged();
            if(rows.isEmpty()) info("No recent transcriptions.");
        } else if(!selected.equals(reply.optString("id"))) {
            info("This entry changed. Reopen history to try again.");
        } else if("detail".equals(action)) receiveDetail(reply);
        else if("paste".equals(action)) {
            if(!reply.optBoolean("pasted")) info("Could not paste. Focus a text field on your PC and try again.");
            else if(sendUntil==0) Toast.makeText(this,"Pasted on your PC.",Toast.LENGTH_SHORT).show();
            else if(SystemClock.elapsedRealtime()<=sendUntil && canEnter()) pressEnter();
            else info("Paste complete. Tap Enter again to send.");
        } else info(reply.optBoolean("opened")?"Promptify opened on your PC.":"Could not open Promptify. Try again.");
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
                } else if(more && !details && pendingTap==null && secondTap==null && hasWindowFocus()
                        && list.getChildCount()>0 && list.getLastVisiblePosition()>=rows.size()-4) {
                    // Request once near the end, including when a page fits on a tall screen.
                    more=false;
                    query("list",null);
                }
            }
            updateEnter();
            main.postDelayed(this,request==null?150:40);
        }
    };
    @Override protected void onStart() { super.onStart(); main.post(poll); }
    @Override public void onWindowFocusChanged(boolean focused) {
        super.onWindowFocusChanged(focused);
        if(!focused) { cancelTap(); enterAfterPasteUntil=0; }
        updateEnter();
    }
    @Override protected void onPause() {
        enterAfterPasteUntil=0;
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
        if(details) { cancel(); showList(); }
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
        try {
            for(int i=0;i<examples.length;i++) {
                String[] example=examples[i];
                JSONArray prompts=new JSONArray();
                if(example.length>1) prompts.put(example[1]);
                rows.add(new JSONObject().put("id","sample"+i)
                        .put("text",example[0]).put("prompts",prompts));
            }
        } catch(JSONException impossible) { throw new AssertionError(impossible); }
        showList();
    }
}
