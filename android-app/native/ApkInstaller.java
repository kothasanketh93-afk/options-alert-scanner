package com.sanketh.optionsscanner;

import android.content.Intent;
import android.net.Uri;
import android.provider.Settings;
import android.util.Base64;
import androidx.core.content.FileProvider;
import com.getcapacitor.JSObject;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;
import java.io.File;
import java.io.FileOutputStream;

/** Writes an APK (base64, fetched by the web layer with the Access cookie) to the cache and opens Android's installer. */
@CapacitorPlugin(name = "ApkInstaller")
public class ApkInstaller extends Plugin {
    @PluginMethod
    public void install(PluginCall call) {
        String b64 = call.getString("base64");
        if (b64 == null || b64.length() < 1000) { call.reject("no apk data"); return; }
        try {
            if (!getContext().getPackageManager().canRequestPackageInstalls()) {
                Intent s = new Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.parse("package:" + getContext().getPackageName()));
                s.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                getContext().startActivity(s);
                JSObject r = new JSObject(); r.put("status", "need_permission"); call.resolve(r); return;
            }
            File dir = new File(getContext().getCacheDir(), "apk"); dir.mkdirs();
            File f = new File(dir, "update.apk");
            try (FileOutputStream o = new FileOutputStream(f)) { o.write(Base64.decode(b64, Base64.DEFAULT)); }
            Uri u = FileProvider.getUriForFile(getContext(), getContext().getPackageName() + ".fileprovider", f);
            Intent i = new Intent(Intent.ACTION_VIEW);
            i.setDataAndType(u, "application/vnd.android.package-archive");
            i.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_ACTIVITY_NEW_TASK);
            getContext().startActivity(i);
            JSObject r = new JSObject(); r.put("status", "launched"); call.resolve(r);
        } catch (Exception e) { call.reject("install failed: " + e.getMessage()); }
    }
}
