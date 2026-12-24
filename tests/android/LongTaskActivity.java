package com.example.pocketdive;
import android.app.Activity;
import android.content.SharedPreferences;
import android.os.Bundle;
import android.util.Base64;
import android.util.Log;
import android.graphics.Color;
import android.graphics.Canvas;
import android.graphics.Typeface;
import android.view.View;
import android.view.Gravity;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.ScrollView;
import org.json.JSONArray;
import org.json.JSONObject;

public final class LongTaskActivity extends Activity {
    private JSONArray pages;
    private int index, wrong;
    private String nonce;
    private LinearLayout root;
    private SharedPreferences persisted;
    private int touches;

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        getWindow().getDecorView().setSystemUiVisibility(View.SYSTEM_UI_FLAG_FULLSCREEN |
            View.SYSTEM_UI_FLAG_HIDE_NAVIGATION | View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY);
        try {
            nonce=getIntent().getStringExtra("receipt");
            if(nonce==null || !nonce.matches("[a-f0-9]{32}")) throw new IllegalArgumentException();
            pages = new JSONArray(new String(Base64.decode(getIntent().getStringExtra("pages"), Base64.DEFAULT), "UTF-8"));
            if (pages.length()<1 || pages.length()>40) throw new IllegalArgumentException();
        } catch (Exception e) { finish(); return; }
        String mode=getIntent().getStringExtra("stateful");
        if ("start".equals(mode) || "reopen".equals(mode)) {
            persisted=getSharedPreferences("pocket-state-"+nonce,MODE_PRIVATE);
            try {
                if ("start".equals(mode)) {
                    SharedPreferences.Editor editor=persisted.edit().clear().putString("Language","English")
                        .putInt("_touches",0).putInt("_wrong",0).putInt("_scroll_max",0);
                    for(int i=0;i<pages.length();i++) {
                        JSONObject page=pages.getJSONObject(i);
                        editor.putString(page.getString("title"),page.getString("initial"));
                    }
                    if(!editor.commit()) throw new IllegalStateException("initial state write failed");
                    skipSatisfied();
                } else {
                    if(!persisted.contains("_touches")) throw new IllegalStateException("missing persisted state");
                    touches=persisted.getInt("_touches",0); wrong=persisted.getInt("_wrong",0);
                    index=pages.length();
                }
            } catch(Exception e) { finish(); return; }
        }
        root = new LinearLayout(this) {
            @Override protected void onDraw(Canvas canvas) {
                super.onDraw(canvas);
                postInvalidateDelayed(100);
            }
        };
        root.setBackgroundColor(Color.WHITE);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setGravity(Gravity.CENTER);
        setContentView(root);
        render();
    }

    private TextView label(String title, int size) {
        TextView t=new TextView(this);
        t.setGravity(Gravity.CENTER); t.setTextColor(Color.BLACK); t.setTextSize(size);
        t.setTypeface(Typeface.DEFAULT,Typeface.BOLD); t.setText(title);
        root.addView(t,new LinearLayout.LayoutParams(-1,0,1));
        return t;
    }

    private void skipSatisfied() throws Exception {
        while(index<pages.length()) {
            JSONObject page=pages.getJSONObject(index);
            if(!page.getString("correct").equals(persisted.getString(page.getString("title"),""))) break;
            index++;
        }
    }

    private void receipt(int size) {
        int count=persisted==null?index:touches;
        TextView label=label("TOUCHES "+count+" WRONG "+wrong,size);
        label.setContentDescription("RECEIPT "+nonce+" TOUCHES "+count+" WRONG "+wrong);
    }

    private void render() {
        root.removeAllViews();
        try {
            if(index==pages.length()) {
                label("SUMMARY",38);
                if(persisted!=null) {
                    for(int i=0;i<pages.length();i++) {
                        String title=pages.getJSONObject(i).getString("title");
                        label(title+" = "+persisted.getString(title,"MISSING"),26);
                    }
                    label("Language = "+persisted.getString("Language","MISSING"),26);
                    for(int i=0;i<pages.length();i++) if(pages.getJSONObject(i).optBoolean("scroll",false)) {
                        int offset=persisted.getInt("_scroll_max",0);
                        TextView metric=label("SCROLL OFFSET "+offset,18);
                        metric.setContentDescription("SCROLL OFFSET "+nonce+" "+offset);
                        break;
                    }
                }
                receipt(22);
                return;
            }
            JSONObject page=pages.getJSONObject(index);
            boolean scroll=page.optBoolean("scroll",false);
            TextView heading=label(page.getString("title").toUpperCase(java.util.Locale.ROOT),36);
            LinearLayout optionContainer=root;
            if(scroll) {
                heading.setLayoutParams(new LinearLayout.LayoutParams(-1,0,1));
                ScrollView viewport=new ScrollView(this);
                viewport.setFillViewport(false);
                if(persisted!=null) viewport.setOnScrollChangeListener((v,x,y,oldX,oldY) -> {
                    if(y>persisted.getInt("_scroll_max",0)) persisted.edit().putInt("_scroll_max",y).apply();
                });
                root.addView(viewport,new LinearLayout.LayoutParams(-1,0,5));
                optionContainer=new LinearLayout(this);
                optionContainer.setOrientation(LinearLayout.VERTICAL);
                viewport.addView(optionContainer,new ScrollView.LayoutParams(-1,-2));
            }
            JSONArray opts=page.getJSONArray("options");
            for(int i=0;i<opts.length();i++) {
                String option=opts.getString(i);
                Button b=new Button(this);
                b.setText(option.toUpperCase(java.util.Locale.ROOT)); b.setTextColor(Color.BLACK);
                b.setBackgroundColor(Color.rgb(245,245,245)); b.setTextSize(30);
                int row=Math.round(88*getResources().getDisplayMetrics().density);
                LinearLayout.LayoutParams lp=scroll?new LinearLayout.LayoutParams(-1,row):new LinearLayout.LayoutParams(-1,0,1);
                lp.setMargins(30,scroll?8:20,30,scroll?8:20); optionContainer.addView(b,lp);
                b.setOnClickListener(v -> {
                    if(!option.equals(page.optString("correct"))) wrong++;
                    index++;
                    if(persisted!=null) {
                        touches++;
                        SharedPreferences.Editor editor=persisted.edit().putInt("_touches",touches).putInt("_wrong",wrong);
                        if(!page.optBoolean("fail_write",false)) editor.putString(page.optString("title"),option);
                        if(!editor.commit()) throw new IllegalStateException("state write failed");
                        try { skipSatisfied(); } catch(Exception e) { throw new IllegalStateException(e); }
                    }
                    Log.i("PocketDiveTask","RECEIPT "+nonce+" touches="+index+" wrong="+wrong);
                    render();
                });
            }
            receipt(20);
        } catch(Exception e) { throw new IllegalStateException(e); }
    }
}
