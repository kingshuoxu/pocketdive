package com.example.pocketdive;

import android.accessibilityservice.AccessibilityServiceInfo;
import android.app.Activity;
import android.app.Instrumentation;
import android.app.UiAutomation;
import android.graphics.Rect;
import android.os.Bundle;
import android.os.SystemClock;
import android.view.accessibility.AccessibilityNodeInfo;
import org.json.JSONArray;
import org.json.JSONObject;

/** A snapshot of the tab container only. Never clicks or waits for the clock to stop. */
public final class TabWitness extends Instrumentation {
    private static final String PACKAGE = "org.fossify.clock";
    private final JSONArray tabs = new JSONArray();
    private int visited;
    private int containers;

    @Override public void onCreate(Bundle arguments) {
        super.onCreate(arguments);
        start();
    }

    private static JSONArray bounds(AccessibilityNodeInfo n) {
        Rect r = new Rect();
        n.getBoundsInScreen(r);
        return new JSONArray().put(r.left).put(r.top).put(r.right).put(r.bottom);
    }

    private void visit(AccessibilityNodeInfo n, int depth, boolean inside,
                       boolean selected, JSONArray clickable) throws Exception {
        if (n == null || !n.isVisibleToUser()) return;
        if (++visited > 500 || depth > 40 || !PACKAGE.contentEquals(n.getPackageName())) {
            throw new IllegalStateException("unexpected hierarchy");
        }
        if ((PACKAGE + ":id/main_tabs_holder").equals(n.getViewIdResourceName())) {
            containers++;
            inside = true;
        }
        if (inside) {
            selected |= n.isSelected();
            if (n.isClickable() && n.isEnabled()) clickable = bounds(n);
            CharSequence text = n.getText();
            if (text != null && text.length() > 0 && text.length() < 50) {
                JSONObject row = new JSONObject();
                row.put("label",text.toString());
                row.put("selected",selected);
                row.put("bounds",bounds(n));
                row.put("button",clickable);
                tabs.put(row);
            }
        }
        for (int i=0;i<n.getChildCount();i++) visit(n.getChild(i),depth+1,inside,selected,clickable);
    }

    @Override public void onStart() {
        Bundle result = new Bundle();
        try {
            UiAutomation u = getUiAutomation();
            AccessibilityServiceInfo info = u.getServiceInfo();
            info.flags |= AccessibilityServiceInfo.FLAG_REPORT_VIEW_IDS |
                          AccessibilityServiceInfo.FLAG_INCLUDE_NOT_IMPORTANT_VIEWS;
            u.setServiceInfo(info);
            AccessibilityNodeInfo root = null;
            for (int i=0;i<12 && root==null;i++) {
                root = u.getRootInActiveWindow();
                if (root==null) SystemClock.sleep(100);
            }
            visit(root,0,false,false,null);
            result.putString("tabs",tabs.toString());
            result.putInt("containers",containers);
            finish(Activity.RESULT_OK,result);
        } catch (Exception error) {
            result.putString("failure",error.getClass().getSimpleName());
            finish(Activity.RESULT_CANCELED,result);
        }
    }
}
