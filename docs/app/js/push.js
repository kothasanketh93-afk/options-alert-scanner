/* ---------- Android app: phone push (Firebase Cloud Messaging via the Capacitor shell). No-op in a normal browser. ---------- */
(function(){const C=window.Capacitor;if(!C||!C.isNativePlatform||!C.isNativePlatform())return;const P=C.Plugins&&C.Plugins.PushNotifications;if(!P)return;
  let tok=null;
  const sync=async()=>{if(!tok)return;try{await fetch('/api/push-register',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({token:tok,strategies:getAS()||DEF_ALERT})})}catch(e){}};
  window.pushSync=sync;
  (async()=>{try{
    /* knock sound for the tray notification: needs res/raw/knock.wav inside the APK (added by build_android.yml); the scanner sends to this channel only after the owner approves fcm_notify.CHANNEL_ID=alerts_knock */
    try{await P.createChannel({id:'alerts_knock',name:'Trade alerts (knock)',description:'Entry, stop-loss and target alerts',importance:5,visibility:1,vibration:true,sound:'knock.wav'})}catch(e){}
    try{await P.createChannel({id:'alerts',name:'Trade alerts',description:'Entry, stop-loss and target alerts',importance:5,visibility:1,vibration:true})}catch(e){}
    let p=await P.checkPermissions();if(p.receive==='prompt'||p.receive==='prompt-with-rationale')p=await P.requestPermissions();
    if(p.receive!=='granted')return;
    await P.addListener('registration',t=>{tok=t.value;sync()});
    await P.addListener('registrationError',()=>{});
    /* App open (foreground): Android does not show the tray notification then, so show the in-app toast + beep + vibrate at once.
       __pushSeen makes the 45 s poll skip its own toast for the same event (it still refreshes its seen-state). */
    await P.addListener('pushNotificationReceived',n=>{try{window.__pushSeen=Date.now();pushTrade(n);const t=(n&&n.title)||'LKX',b=(n&&n.body)||'';notify(t,b,/stop-loss|sl hit|stopped|failed/i.test(t)?'bad':/target|t2|t1/i.test(t)?'ok':'')}catch(e){}});
    await P.addListener('pushNotificationActionPerformed',a=>{try{openFromPush(a&&a.notification)}catch(e){}});
    const pullTray=async()=>{try{const r=await P.getDeliveredNotifications();for(const n of (r&&r.notifications)||[])nlogAdd(n.title||'LKX',n.body||'','', 'tray')}catch(e){}};
    pullTray();document.addEventListener('visibilitychange',()=>{if(!document.hidden)pullTray()});
    await P.register();
  }catch(e){}})();
})();
