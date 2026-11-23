package com.humanfall.app;

import android.content.Context;
import android.print.PrintAttributes;
import android.print.PrintDocumentAdapter;
import android.print.PrintManager;
import android.webkit.WebView;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;

/**
 * '진료용 기록'을 PDF로 저장하거나 인쇄 (7단계, 사용자 결정 2026-11-20). 앱의 WebView 에서는 브라우저 인쇄
 * (window.print)가 동작하지 않아 안드로이드 인쇄 화면을 엶. 거기서 'PDF로 저장'이나 프린터를 고름.
 * 지금 보이는 웹 화면을 그대로 넘기고, 앱이 따로 파일을 저장하거나 보내지 않음.
 */
@CapacitorPlugin(name = "Print")
public class PrintPlugin extends Plugin {
    @PluginMethod
    public void print(PluginCall call) {
        String title = call.getString("title", "낙상 기록");
        getActivity().runOnUiThread(() -> {
            try {
                WebView web = getBridge().getWebView();
                PrintManager pm = (PrintManager) getActivity().getSystemService(Context.PRINT_SERVICE);
                PrintDocumentAdapter adapter = web.createPrintDocumentAdapter(title);
                pm.print(title, adapter, new PrintAttributes.Builder().setMediaSize(PrintAttributes.MediaSize.ISO_A4).build());
                call.resolve();
            } catch (RuntimeException e) {
                call.reject("인쇄 화면을 열지 못했어요", e);
            }
        });
    }
}
