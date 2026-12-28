package com.example.pocketdive;

import android.app.Activity;
import android.os.Bundle;
import android.content.SharedPreferences;
import android.graphics.Color;
import android.view.Gravity;
import android.view.View;
import android.view.WindowManager;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.util.Log;

public final class CarMarketActivity extends Activity {
    private LinearLayout list;
    private SharedPreferences prefs;
    private String fuel, mode, id;
    private int clicks;

    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        id = getIntent().getStringExtra("trial");
        mode = getIntent().getStringExtra("mode");
        if(id==null || !id.matches("[a-f0-9]{16}") || mode==null) {finish();return;}
        prefs=getSharedPreferences("car-market-"+id,MODE_PRIVATE);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        getWindow().getDecorView().setSystemUiVisibility(View.SYSTEM_UI_FLAG_FULLSCREEN |
            View.SYSTEM_UI_FLAG_HIDE_NAVIGATION | View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY);
        list = new LinearLayout(this);
        list.setBackgroundColor(Color.WHITE);
        list.setOrientation(LinearLayout.VERTICAL);
        list.setGravity(Gravity.CENTER_VERTICAL);
        setContentView(list);
        if("reopen".equals(mode)) {
            String f=prefs.getString("fuel","EMPTY"), s=prefs.getString("sort","EMPTY");
            Log.i("MarketCheck",id+" REOPEN fuel="+f+" sort="+s);
            if(prefs.contains("fuel")) results(f,s); else line("No saved filters",null);
        } else if("entry".equals(mode)) {
            line("Browse cars",null); line("Filters",v -> fuelPage());
            line("Favorites",v -> {list.removeAllViews();line("No favorites",null);});
        } else fuelPage();
    }

    private void line(final String label, final View.OnClickListener action) {
        TextView row=new TextView(this);
        row.setText(label);
        row.setTextSize(27);
        row.setTextColor(Color.rgb(15,27,43));
        row.setGravity(Gravity.CENTER_VERTICAL);
        row.setPadding(36,0,0,0);
        row.setBackgroundColor(action==null?Color.WHITE:Color.rgb(240,244,248));
        LinearLayout.LayoutParams p=new LinearLayout.LayoutParams(-1,92);
        p.setMargins(22,8,22,8);
        list.addView(row,p);
        if(action!=null) row.setOnClickListener(v -> {
            Log.i("MarketCheck",id+" CHOICE "+(++clicks)+" "+label);
            action.onClick(v);
        });
    }

    private void fuelPage() {
        list.removeAllViews();
        line("Fuel",null);
        for(final String value:new String[]{"Hybrid","Electric","Petrol"})
            line(value,v -> {fuel=value;sortPage();});
    }

    private void sortPage() {
        list.removeAllViews();
        line("Sort",null);
        for(final String value:new String[]{"Mileage","Price","Year"})
            line(value,v -> {
                String sort="wrong".equals(mode)?"Year":value;
                boolean stored=!"drop".equals(mode) && prefs.edit().putString("fuel",fuel).putString("sort",sort).commit();
                Log.i("MarketCheck",id+" WRITE "+stored);
                results(fuel,sort);
            });
    }
    private void results(String f,String s) {
        list.removeAllViews();line("Results",null);line("Fuel: "+f,null);line("Sort: "+s,null);
    }
}
