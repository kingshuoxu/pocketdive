package com.example.pocketdive;

import android.app.Activity;
import android.content.SharedPreferences;
import android.graphics.Color;
import android.os.Bundle;
import android.os.Process;
import android.util.Base64;
import android.util.Log;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.WindowManager;
import android.widget.LinearLayout;
import android.widget.TextView;
import org.json.JSONArray;
import org.json.JSONObject;
import java.util.Iterator;

/** Offline menu fixture. It never receives a goal, expected selections or route. */
public final class PlanningActivity extends Activity {
    private LinearLayout root;
    private String trial, fault, heading;
    private JSONObject app;
    private SharedPreferences store;
    private final JSONObject state = new JSONObject();
    private boolean chinese;
    private int clicks;
    private interface Action { void run() throws Exception; }

    private void note(String event, Object data) {
        Log.i("PDPlanV2", trial + " " + event + " " + data);
    }

    @Override protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        try {
            trial = getIntent().getStringExtra("trial");
            if (trial == null || !trial.matches("[0-9a-f]{32}")) throw new IllegalArgumentException();
            getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
            getWindow().getDecorView().setSystemUiVisibility(
                android.view.View.SYSTEM_UI_FLAG_FULLSCREEN | android.view.View.SYSTEM_UI_FLAG_HIDE_NAVIGATION |
                android.view.View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY);
            root = new LinearLayout(this);
            root.setBackgroundColor(Color.rgb(243,246,250));
            root.setOrientation(LinearLayout.VERTICAL);
            root.setPadding(24,66,24,0);
            setContentView(root);
            store = getSharedPreferences("pd-plan-" + trial, MODE_PRIVATE);
            String stage = getIntent().getStringExtra("stage");
            if ("reopen".equals(stage)) {
                // Read only from the app's private storage in the new process.
                JSONObject disk = new JSONObject(store.getString("capture", "{}"));
                note("REOPEN", new JSONObject().put("pid", Process.myPid())
                    .put("keys", store.getAll().size()).put("record", disk));
                title(disk.optString("summary", "Empty"));
                if (disk.has("fields")) rows(disk.getJSONObject("fields"));
                return;
            }
            if (!"start".equals(stage) || !store.getAll().isEmpty()) throw new IllegalStateException();
            app = new JSONObject(new String(Base64.decode(getIntent().getStringExtra("app"), Base64.DEFAULT), "UTF-8"));
            fault = getIntent().getStringExtra("fault");
            chinese = "chi_sim".equals(app.getString("lang"));
            note("START", new JSONObject().put("pid", Process.myPid()).put("keys", store.getAll().size()));
            show(app.getJSONObject("menu"), true);
        } catch (Exception error) {
            note("ERROR", "start");
            finish();
        }
    }

    private void line(final String text, final String phase, final Action action) {
        boolean title = root.getChildCount() == 0;
        TextView row = new TextView(this);
        row.setText(text);
        row.setTextSize(TypedValue.COMPLEX_UNIT_PX, title ? 32 : 27);
        row.setTextColor(Color.rgb(16,23,41));
        boolean right = action != null && ((root.getChildCount() % 2 == 0) != app.optBoolean("mirror"));
        row.setGravity(Gravity.CENTER_VERTICAL | (right ? Gravity.RIGHT : Gravity.LEFT));
        row.setPadding(20,0,20,0);
        if (!title) row.setBackgroundColor(Color.WHITE);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(-1, title ? 84 : 92);
        lp.bottomMargin = title ? 38 : 24;
        root.addView(row, lp);
        if (action != null) row.setOnClickListener(v -> {
            try {
                note("TOUCH", new JSONObject().put("number", ++clicks).put("heading", heading)
                    .put("label", text).put("phase", phase));
                action.run();
            } catch (Exception e) {
                note("ERROR", "click");
                finish();
            }
        });
    }

    private void title(String text) {
        heading = text;
        root.removeAllViews();
        line(text, null, null);
    }

    private void rows(JSONObject fields) throws Exception {
        Iterator<String> it = fields.keys();
        while (it.hasNext()) {
            String key = it.next();
            line(key + (chinese ? " = " : ": ") + fields.getString(key), null, null);
        }
    }

    private void show(JSONObject menu, boolean first) throws Exception {
        if (menu.has("fields")) {
            edit(menu.getJSONObject("fields"));
            return;
        }
        title(app.getString("title"));
        Iterator<String> it = menu.keys();
        while (it.hasNext()) {
            final String key = it.next();
            line(key, "navigate", () -> {
                if ("recover".equals(fault) && clicks == 1) {
                    title(chinese ? "暂不可用" : "Unavailable");
                    line(chinese ? "返回" : "Back", "return", () -> show(app.getJSONObject("menu"), true));
                } else show(menu.getJSONObject(key), false);
            });
        }
        if (!first) line(chinese ? "返回首页" : "Main menu", "return",
                         () -> show(app.getJSONObject("menu"), true));
    }

    private void edit(JSONObject fields) throws Exception {
        Iterator<String> it = fields.keys();
        while (it.hasNext()) {
            final String key = it.next();
            if (state.has(key)) continue;
            title(key);
            JSONArray options = fields.getJSONArray(key);
            for (int i=0; i<options.length(); i++) {
                final String value = options.getString(i);
                line(value, "field", () -> { state.put(key, value); edit(fields); });
            }
            return;
        }
        note("ATTEMPT", state);
        if (!"dropped".equals(fault)) {
            JSONObject actual = new JSONObject(state.toString());
            if ("corrupt".equals(fault)) {
                String key = fields.keys().next();
                JSONArray options = fields.getJSONArray(key);
                for (int i=0; i<options.length(); i++) {
                    if (!state.getString(key).equals(options.getString(i))) {
                        actual.put(key, options.getString(i));
                        break;
                    }
                }
            }
            JSONObject data = new JSONObject().put("fields", actual).put("trial", trial)
                .put("summary", app.getString("summary")).put("touches", clicks);
            if (!store.edit().putString("capture", data.toString()).commit()) throw new IllegalStateException();
            note("WRITE", actual);
        }
        title(app.getString("summary"));
        rows(state);
        note("SHOWN", heading);
    }
}
