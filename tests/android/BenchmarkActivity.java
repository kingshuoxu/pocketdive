package com.example.pocketdive;

import android.app.Activity;
import android.graphics.Canvas;
import android.graphics.Color;
import android.os.Bundle;
import android.util.Base64;
import android.util.Log;
import android.view.Gravity;
import android.view.MotionEvent;
import android.view.View;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.TextView;
import java.nio.charset.StandardCharsets;
import org.json.JSONArray;
import org.json.JSONObject;
import org.json.JSONException;

public final class BenchmarkActivity extends Activity {
    private static final String TAG = "PocketDiveBench";
    private JSONArray pages;
    private int page = 0;

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        getWindow().getDecorView().setSystemUiVisibility(
            View.SYSTEM_UI_FLAG_FULLSCREEN | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION |
            View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY);
        try {
            String data = getIntent().getStringExtra("scenario");
            if (data == null || data.length() > 12000) throw new IllegalArgumentException();
            pages = new JSONArray(new String(Base64.decode(data, Base64.URL_SAFE), StandardCharsets.UTF_8));
            if (pages.length() < 1 || pages.length() > 10) throw new IllegalArgumentException();
            render();
        } catch (RuntimeException | JSONException error) {
            Log.e(TAG, "fixture_error");
            finish();
        }
    }

    @Override public boolean dispatchTouchEvent(MotionEvent event) {
        if (event.getActionMasked() == MotionEvent.ACTION_DOWN) Log.i(TAG, "down page=" + page);
        return super.dispatchTouchEvent(event);
    }

    private void render() throws JSONException {
        JSONObject spec = pages.getJSONObject(page);
        JSONArray buttons = spec.getJSONArray("buttons");
        if (buttons.length() != 6) throw new IllegalArgumentException();
        LinearLayout root = new LinearLayout(this) {
            @Override protected void onDraw(Canvas canvas) {
                super.onDraw(canvas);
                postInvalidateDelayed(125);
            }
        };
        root.setOrientation(LinearLayout.VERTICAL);
        root.setBackgroundColor(Color.WHITE);
        TextView marker = new TextView(this);
        marker.setText(spec.getString("marker"));
        marker.setTextColor(Color.BLACK);
        marker.setTextSize(30);
        marker.setGravity(Gravity.CENTER);
        root.addView(marker, new LinearLayout.LayoutParams(-1, 100));
        for (int row = 0; row < 3; row++) {
            LinearLayout line = new LinearLayout(this);
            root.addView(line, new LinearLayout.LayoutParams(-1, 0, 1f));
            for (int col = 0; col < 2; col++) {
                int slot = row * 2 + col;
                if (buttons.isNull(slot)) {
                    line.addView(new View(this), new LinearLayout.LayoutParams(0, -1, 1f));
                    continue;
                }
                JSONObject config = buttons.getJSONObject(slot);
                Button b = new Button(this);
                b.setAllCaps(false);
                b.setText(config.getString("text"));
                b.setTextSize((float) config.optDouble("size", 28));
                b.setTextColor(Color.BLACK);
                b.setBackgroundColor(Color.WHITE);
                b.setPadding(4, 0, 4, 0);
                b.setElevation(0);
                b.setStateListAnimator(null);
                line.addView(b, new LinearLayout.LayoutParams(0, -1, 1f));
                b.setOnClickListener(v -> {
                    Log.i(TAG, "clicked page=" + page + " slot=" + slot);
                    if (config.optBoolean("advance") && page + 1 < pages.length()) {
                        page++;
                        try {
                            render();
                        } catch (JSONException error) {
                            Log.e(TAG, "fixture_error");
                            finish();
                        }
                    }
                });
            }
        }
        setContentView(root);
        Log.i(TAG, "rendered page=" + page);
    }
}
