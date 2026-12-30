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

/** Captures a visible hierarchy. This instrumentation has no input method. */
public final class MenuWitness extends Instrumentation {
    private final JSONArray nodes = new JSONArray();
    private String pkg;

    @Override public void onCreate(Bundle arguments) {
        super.onCreate(arguments);
        start();
    }

    private String text(CharSequence v) {
        return v==null ? "" : v.toString();
    }

    private void visit(AccessibilityNodeInfo n, int parent, int depth) throws Exception {
        if (n==null || !n.isVisibleToUser()) return;
        if (depth>55 || nodes.length()>=400 || !pkg.equals(text(n.getPackageName())) || n.isPassword())
            throw new IllegalStateException("foreign or unexpected node");
        Rect b=new Rect();
        n.getBoundsInScreen(b);
        JSONObject row=new JSONObject();
        row.put("text",text(n.getText())).put("desc",text(n.getContentDescription()))
           .put("role",text(n.getClassName())).put("id",text(n.getViewIdResourceName()))
           .put("rect",new JSONArray().put(b.left).put(b.top).put(b.right).put(b.bottom))
           .put("focused",n.isFocused()).put("editable",n.isEditable()).put("parent",parent).put("click",n.isClickable()).put("enabled",n.isEnabled())
           .put("check",n.isCheckable()).put("scroll",n.isScrollable()).put("checked",n.isChecked());
        int index=nodes.length();
        nodes.put(row);
        for(int i=0;i<n.getChildCount();i++)visit(n.getChild(i),index,depth+1);
    }

    // Only failures before a tree is available permit a fresh read.
    private static final class ObserverUnavailable extends Exception {}

    @Override public void onStart() {
        Bundle b=new Bundle();
        try {
            UiAutomation ui=getUiAutomation();
            if (ui == null) throw new ObserverUnavailable();
            AccessibilityServiceInfo info=ui.getServiceInfo();
            if (info == null) throw new ObserverUnavailable();
            info.flags |= AccessibilityServiceInfo.FLAG_REPORT_VIEW_IDS |
                          AccessibilityServiceInfo.FLAG_INCLUDE_NOT_IMPORTANT_VIEWS;
            ui.setServiceInfo(info);
            AccessibilityNodeInfo root=null;
            for(int i=0;i<30 && root==null;i++){
                root=ui.getRootInActiveWindow();
                if(root==null)SystemClock.sleep(100);
            }
            if (root == null) throw new ObserverUnavailable();
            pkg=text(root.getPackageName());
            if(!pkg.equals("com.android.settings")&&!pkg.equals("com.android.settings.intelligence")&&!pkg.equals("org.fossify.clock"))
                throw new IllegalStateException("wrong app");
            visit(root,-1,0);
            b.putString("snapshot",new JSONObject().put("package",pkg).put("nodes",nodes).toString());
            finish(Activity.RESULT_OK,b);
        }catch(Exception e){
            b.putString("failure",e.getClass().getSimpleName());
            finish(Activity.RESULT_CANCELED,b);
        }
    }
}
