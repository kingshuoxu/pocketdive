package com.example.pocketdive;

import android.app.Activity;
import android.os.Bundle;
import android.os.SystemClock;
import android.util.Log;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Typeface;
import android.view.Gravity;
import android.view.MotionEvent;
import android.view.View;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.LinearLayout;

public final class FixtureActivity extends Activity {
    private int taps;

    @Override public boolean dispatchTouchEvent(MotionEvent event) {
        if (event.getActionMasked() == MotionEvent.ACTION_DOWN || event.getActionMasked() == MotionEvent.ACTION_UP) {
            Log.i("PocketDiveFixture", "touch_" + (event.getActionMasked() == MotionEvent.ACTION_DOWN ? "down" : "up")
                + " android_uptime_ms=" + SystemClock.uptimeMillis()
                + " event_uptime_ms=" + event.getEventTime()
                + " at=" + (int) event.getX() + "," + (int) event.getY());
        }
        return super.dispatchTouchEvent(event);
    }

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        getWindow().getDecorView().setSystemUiVisibility(
            View.SYSTEM_UI_FLAG_FULLSCREEN | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION |
            View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY);
        LinearLayout root = new LinearLayout(this) {
            @Override protected void onDraw(Canvas canvas) {
                super.onDraw(canvas);
                // Redraw identical content; a static launcher need not produce video frames.
                postInvalidateDelayed(100);
            }
        };
        root.setBackgroundColor(Color.WHITE);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setGravity(Gravity.CENTER);
        setContentView(root);
        addButton(root);
        if (getIntent().getBooleanExtra("duplicate", false)) addButton(root);
    }

    private void addButton(LinearLayout root) {
        Button button = new Button(this);
        button.setBackgroundColor(Color.WHITE);
        button.setTextColor(Color.BLACK);
        button.setTextSize(40);
        button.setTypeface(Typeface.MONOSPACE, Typeface.BOLD);
        button.setText("ENABLE");
        LinearLayout.LayoutParams layout = new LinearLayout.LayoutParams(-1, (int)
            (110 * getResources().getDisplayMetrics().density));
        layout.topMargin = (int) (18 * getResources().getDisplayMetrics().density);
        root.addView(button, layout);
        button.setOnClickListener(view -> {
            taps++;
            button.setText("DONE");
            Log.i("PocketDiveFixture", "received_enable_tap=" + taps + " android_uptime_ms=" + SystemClock.uptimeMillis());
        });
    }
}
