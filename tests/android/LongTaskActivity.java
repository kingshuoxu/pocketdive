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
import android.widget.EditText;
import android.text.InputType;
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
        String textMode=getIntent().getStringExtra("text-smoke");
        if(textMode!=null) {
            try { renderTextSmoke(textMode); } catch(Exception e) { finish(); }
            return;
        }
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

    // Separate native-input fixture; no target or expected literal is given
    // to it. Only the actual edited values may be committed.
    private void renderTextSmoke(String mode) throws Exception {
        if(!"start".equals(mode) && !"reopen".equals(mode)) throw new IllegalArgumentException();
        if(pages.length()!=2) throw new IllegalArgumentException();
        final String[] keys={pages.getJSONObject(0).getString("title"),pages.getJSONObject(1).getString("title")};
        if(keys[0].equalsIgnoreCase(keys[1]) || !keys[0].matches("[A-Za-z][A-Za-z0-9 ]{0,23}")
            || !keys[1].matches("[A-Za-z][A-Za-z0-9 ]{0,23}")) throw new IllegalArgumentException();
        SharedPreferences store=getSharedPreferences("pocket-text-"+nonce,MODE_PRIVATE);
        if("start".equals(mode)) {
            if(!store.edit().clear().putString(keys[0],pages.getJSONObject(0).getString("initial"))
                    .putString(keys[1],pages.getJSONObject(1).getString("initial")).putInt("writes",0).putInt("focuses",0).commit())
                throw new IllegalStateException("initial state not saved");
        } else if(!store.contains("writes")) throw new IllegalStateException("missing state");
        getWindow().getDecorView().setSystemUiVisibility(0);
        getWindow().setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_ADJUST_RESIZE |
                WindowManager.LayoutParams.SOFT_INPUT_STATE_ALWAYS_HIDDEN);
        // Keep the disposable form's continuous capture alive even while
        // no field is focused; this mirrors the existing long-task fixture.
        LinearLayout box=new LinearLayout(this) {
            @Override protected void onDraw(Canvas canvas) {
                super.onDraw(canvas); postInvalidateDelayed(100);
            }
        };
        box.setBackgroundColor(Color.WHITE);
        box.setOrientation(LinearLayout.VERTICAL); box.setPadding(24,16,24,16);
        box.setFocusableInTouchMode(true); setContentView(box);
        TextView receipt=new TextView(this);
        receipt.setText("TEXT WRITES "+store.getInt("writes",0));
        receipt.setContentDescription("TEXT RECEIPT "+nonce+" "+store.getInt("writes",0));
        box.addView(receipt);
        if("reopen".equals(mode)) {
            TextView counter=new TextView(this); counter.setText("FOCUSES "+store.getInt("focuses",0));
            counter.setContentDescription("text-focus-count-"+nonce); box.addView(counter);
            for(String key:keys) {
                TextView value=new TextView(this); value.setText(store.getString(key,"MISSING"));
                value.setContentDescription("text-stored-"+key+"-"+nonce); box.addView(value);
                TextView marker=new TextView(this); marker.setText("VALUE ["+store.getString(key,"MISSING")+"]");
                marker.setContentDescription("text-stored-value-"+key+"-"+nonce); box.addView(marker);
            }
            return;
        }
        TextView focus=new TextView(this); focus.setText("FOCUS NONE"); box.addView(focus);
        focus.setContentDescription("TEXT FOCUS "+nonce+" none");
        EditText[] fields=new EditText[2];
        for(int i=0;i<2;i++) {
            final String key=keys[i];
            TextView label=new TextView(this); label.setText(key);
            label.setTextSize(22); label.setContentDescription("text-label-"+key+"-"+nonce); box.addView(label);
            EditText field=new EditText(this);
            field.setSingleLine(true); field.setInputType(InputType.TYPE_CLASS_TEXT|InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS);
            field.setText(store.getString(key,"")); field.setTextSize(20);
            field.setContentDescription("text-field-"+key+"-"+nonce);
            field.setOnFocusChangeListener((v,hasFocus)->{
                if(hasFocus) { store.edit().putInt("focuses",store.getInt("focuses",0)+1).apply(); focus.setText("FOCUS "+key); focus.setContentDescription("TEXT FOCUS "+nonce+" "+key); }
                else { focus.setText("FOCUS NONE"); focus.setContentDescription("TEXT FOCUS "+nonce+" none"); }
            });
            fields[i]=field; box.addView(field);
        }
        Button save=new Button(this); save.setText("SAVE"); save.setTextSize(20); save.setContentDescription("text-save-"+nonce);
        save.setOnClickListener(v->{
            int writes=store.getInt("writes",0)+1;
            if(!store.edit().putString(keys[0],fields[0].getText().toString())
                    .putString(keys[1],fields[1].getText().toString()).putInt("writes",writes).commit())
                throw new IllegalStateException("save failed");
            receipt.setText("TEXT WRITES "+writes); receipt.setContentDescription("TEXT RECEIPT "+nonce+" "+writes);
        });
        box.addView(save); box.requestFocus();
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
