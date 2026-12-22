package com.example.pocketdive;
import android.app.Activity;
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
import org.json.JSONArray;
import org.json.JSONObject;

public final class LongTaskActivity extends Activity {
    private JSONArray pages;
    private int index, wrong;
    private String nonce;
    private LinearLayout root;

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

    private void receipt(int size) {
        TextView label=label("TOUCHES "+index+" WRONG "+wrong,size);
        label.setContentDescription("RECEIPT "+nonce+" TOUCHES "+index+" WRONG "+wrong);
    }

    private void render() {
        root.removeAllViews();
        try {
            if(index==pages.length()) {
                label("SUMMARY",38);
                receipt(22);
                return;
            }
            JSONObject page=pages.getJSONObject(index);
            label(page.getString("title").toUpperCase(java.util.Locale.ROOT),36);
            JSONArray opts=page.getJSONArray("options");
            for(int i=0;i<opts.length();i++) {
                String option=opts.getString(i);
                Button b=new Button(this);
                b.setText(option.toUpperCase(java.util.Locale.ROOT)); b.setTextColor(Color.BLACK);
                b.setBackgroundColor(Color.rgb(245,245,245)); b.setTextSize(30);
                LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(-1,0,1);
                lp.setMargins(30,20,30,20); root.addView(b,lp);
                b.setOnClickListener(v -> {
                    if(!option.equals(page.optString("correct"))) wrong++;
                    index++;
                    Log.i("PocketDiveTask","RECEIPT "+nonce+" touches="+index+" wrong="+wrong);
                    render();
                });
            }
            receipt(20);
        } catch(Exception e) { throw new IllegalStateException(e); }
    }
}
