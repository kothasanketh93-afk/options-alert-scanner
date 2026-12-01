/* ---------- App lock (PIN on this device) + order-state banner + CSV export. UI-only; no scanner change. ---------- */
const PINK='pin1',pinGet=()=>{try{return JSON.parse(localStorage.getItem(PINK)||'null')}catch(e){return null}};
async function pinHash(p,salt){const k=await crypto.subtle.importKey('raw',new TextEncoder().encode(p),'PBKDF2',false,['deriveBits']);return hex(await crypto.subtle.deriveBits({name:'PBKDF2',hash:'SHA-256',salt:Uint8Array.from(salt.match(/../g).map(x=>parseInt(x,16))),iterations:150000},k,256))}
async function pinSet(p){const salt=hex(crypto.getRandomValues(new Uint8Array(16)));localStorage.setItem(PINK,JSON.stringify({s:salt,h:await pinHash(p,salt)}))}
let lkBuf='',lkFail=0,lkWait=0,lkAt=0,lkMode='unlock',lkNew='',lkDone=null;
const lkShow=(mode,msg,done)=>{lkMode=mode;lkBuf='';lkNew='';lkDone=done||null;const L=$('#lock');L.hidden=false;lkDraw(msg||T('Enter PIN','PIN నమోదు చేయండి'))};
function lkDraw(msg){$('#lkm').textContent=msg;[...$('#lkd').children].forEach((d,i)=>d.classList.toggle('on',i<lkBuf.length))}
async function lkOk(){if(lkBuf.length<4)return;
  if(lkMode==='unlock'){const now=Date.now();if(now<lkWait){lkBuf='';return lkDraw(T('Wait '+Math.ceil((lkWait-now)/1000)+'s','ఆగండి '+Math.ceil((lkWait-now)/1000)+'సె'))}
    const p=pinGet();if(p&&await pinHash(lkBuf,p.s)===p.h){lkFail=0;lkBuf='';$('#lock').hidden=true;return}
    lkFail++;lkBuf='';const lk=$('#lock .lk');lk.classList.add('bad');setTimeout(()=>lk.classList.remove('bad'),350);if(lkFail>=5){lkWait=Date.now()+30000*(lkFail-4);return lkDraw(T('Too many tries. Wait 30s','చాలా తప్పులు. 30సె ఆగండి'))}lkDraw(T('Wrong PIN','తప్పు PIN'));return}
  if(lkMode==='new'){lkNew=lkBuf;lkBuf='';lkMode='confirm';return lkDraw(T('Repeat the PIN','PIN మళ్ళీ నమోదు'))}
  if(lkMode==='confirm'){if(lkBuf!==lkNew){lkBuf='';lkMode='new';return lkDraw(T('Did not match. New PIN (4-6 digits)','సరిపోలలేదు. కొత్త PIN (4-6 అంకెలు)'))}
    await pinSet(lkBuf);$('#lock').hidden=true;toast(T('App lock on','యాప్ లాక్ ఆన్'),'');if(lkDone)lkDone();return}
  if(lkMode==='verify'){const p=pinGet();if(p&&await pinHash(lkBuf,p.s)===p.h){$('#lock').hidden=true;if(lkDone)lkDone();return}lkBuf='';lkDraw(T('Wrong PIN','తప్పు PIN'))}}
$('#lkp').addEventListener('click',e=>{const b=e.target.closest('button');if(!b)return;const k=b.dataset.k;
  if(k==='x')lkBuf=lkBuf.slice(0,-1);else if(k==='ok')return lkOk();else if(lkBuf.length<6)lkBuf+=k;lkDraw($('#lkm').textContent);if(lkBuf.length===6)lkOk()});
const lkIfOn=()=>{if(pinGet()&&!started0)lkShow('unlock')};let started0=false;
document.addEventListener('visibilitychange',()=>{if(document.hidden)lkAt=Date.now();else if(pinGet()&&lkAt&&Date.now()-lkAt>60000&&$('#lock').hidden)lkShow('unlock')});
document.addEventListener('click',e=>{const b=e.target.closest('[data-pin],[data-csv]');if(!b)return;
  if(b.dataset.csv!==undefined)return exportCsv(b.dataset.csv);
  const a=b.dataset.pin;if(a==='set')lkShow('new',T('New PIN (4-6 digits)','కొత్త PIN (4-6 అంకెలు)'),()=>render());
  if(a==='off')lkShow('verify',T('Enter PIN to turn off','ఆఫ్ చేయడానికి PIN'),()=>{try{localStorage.removeItem(PINK)}catch(x){}toast(T('App lock off','యాప్ లాక్ ఆఫ్'),'');render()})});
async function bannerSync(){const el=$('#edu');if(!el)return;try{const j=await fetch('/broker/status',{cache:'no-store'}).then(r=>r.ok?r.json():null);
  if(j&&j.liveOrders)el.innerHTML='<b>🔴 '+T('Live orders UNLOCKED','లైవ్ ఆర్డర్లు అన్‌లాక్')+'</b> · '+T('real money, not paper','నిజమైన డబ్బు, పేపర్ కాదు');
  else if(j)el.innerHTML='<b>🔒 '+T('Orders locked','ఆర్డర్లు లాక్')+'</b> · '+T('paper trades, not advice','పేపర్ ట్రేడ్లు, సలహా కాదు')}catch(e){}}
async function exportCsv(kind){const rows=(await ledger()).slice().sort((a,b)=>(a.date+a.at).localeCompare(b.date+b.at));
  const q=v=>{v=v==null?'':String(v);return /[",\n]/.test(v)?'"'+v.replace(/"/g,'""')+'"':v};
  const H=['date','market','alert_time','source','engine','strategy','symbol','direction','strike','status','net_inr_1lot','realistic_net_inr_1lot'];
  const out=[H.join(',')].concat(rows.map(t=>[t.date,t.mkt,t.at,t.src,t.eng,t.strat,t.sym,t.dir,t.strike,t.status,t.inr!=null?t.inr.toFixed(0):'',t.real!=null?t.real.toFixed(0):''].map(q).join(','))).join('\n');
  const name='scanner-trades-'+new Date().toISOString().slice(0,10)+'.csv',blob=new Blob([out],{type:'text/csv'});
  try{const f=new File([blob],name,{type:'text/csv'});if(navigator.canShare&&navigator.canShare({files:[f]})){await navigator.share({files:[f],title:name});return}}catch(e){if(e&&e.name==='AbortError')return}
  const a=document.createElement('a');a.href=URL.createObjectURL(blob);a.download=name;document.body.appendChild(a);a.click();setTimeout(()=>{URL.revokeObjectURL(a.href);a.remove()},1500);toast(T('CSV saved: '+rows.length+' trades','CSV సేవ్: '+rows.length+' ట్రేడ్లు'),'')}

/* ---------- App updates card: the web part is always the latest; only the APK shell needs a manual install ---------- */
const inApk=()=>{const C=window.Capacitor;return !!(C&&C.isNativePlatform&&C.isNativePlatform())};
async function updSync(){const el=$('#upd');if(!el)return;let j=null;try{j=await fetch('/download/version',{cache:'no-store'}).then(r=>r.ok?r.json():null)}catch(e){}
  const ui=$('#updin');if(ui&&inApk()&&window.Capacitor.isPluginAvailable&&window.Capacitor.isPluginAvailable('ApkInstaller'))ui.hidden=false;
  if(!j||!j.uploaded){el.textContent=T('Screens and data update by themselves. Could not check the APK just now.','స్క్రీన్లు, డేటా వాటంతట అవే అప్‌డేట్ అవుతాయి. APK ను ఇప్పుడు తనిఖీ చేయలేకపోయాం.');return}
  let seen=null;try{seen=localStorage.getItem('apkSeen')}catch(e){}
  const d=new Date(j.uploaded),ds=d.toLocaleString('en-IN',{day:'numeric',month:'short',hour:'2-digit',minute:'2-digit',timeZone:'Asia/Kolkata'}),isNew=!seen||seen<j.uploaded;
  el.innerHTML=T('Screens and data update by themselves. Only the Android shell needs a manual install. Latest APK: ','స్క్రీన్లు, డేటా వాటంతట అవే అప్‌డేట్ అవుతాయి. Android షెల్ మాత్రమే చేతితో ఇన్‌స్టాల్ చేయాలి. తాజా APK: ')+'<b>'+ds+' IST</b>. '+(seen?(isNew?'<b>'+T('A newer APK is available.','కొత్త APK అందుబాటులో ఉంది.')+'</b>':T('You already fetched this one.','ఇది ఇప్పటికే తీసుకున్నారు.')):T('Fetch it if you have not updated since then.','ఆ తర్వాత అప్‌డేట్ చేయకపోతే తీసుకోండి.'));
  el.dataset.up=j.uploaded}
document.addEventListener('click',e=>{const b=e.target.closest('[data-upd]');if(!b)return;
  if(b.dataset.upd==='in'){updInstall(b);return}
  if(b.dataset.upd==='apk'&&inApk()){e.preventDefault();const u=location.origin+'/download';try{navigator.clipboard.writeText(u)}catch(x){}toast(T('Link copied. Open Chrome and paste it','లింక్ కాపీ అయింది. Chrome తెరిచి పేస్ట్ చేయండి'),u,'');}
  if(b.dataset.upd==='apk'){try{localStorage.setItem('apkSeen',($('#upd')||{dataset:{}}).dataset.up||new Date().toISOString())}catch(x){}return}
  try{Object.keys(localStorage).filter(k=>k.startsWith('c:')).forEach(k=>localStorage.removeItem(k))}catch(x){}
  (async()=>{try{if(window.caches){for(const k of await caches.keys())await caches.delete(k)}}catch(x){}location.reload()})()});
new MutationObserver(()=>{if($('#upd')&&!$('#upd').dataset.up&&!$('#upd').dataset.busy){$('#upd').dataset.busy='1';updSync().finally(()=>{const u=$('#upd');if(u)delete u.dataset.busy})}}).observe(document.getElementById('view'),{childList:true});

async function updInstall(b){const msg=$('#upd'),keep=b.textContent;b.disabled=true;
  try{b.textContent=T('Downloading…','డౌన్‌లోడ్…');const r=await fetch('/download/options-scanner.apk',{cache:'no-store'});if(!r.ok||/text\/html/.test(r.headers.get('content-type')||''))throw new Error('login or download failed ('+r.status+')');
    const blob=await r.blob(),b64=await new Promise((ok,no)=>{const f=new FileReader();f.onload=()=>ok(String(f.result).split(',')[1]);f.onerror=no;f.readAsDataURL(blob)});
    const P=window.Capacitor.registerPlugin('ApkInstaller'),res=await P.install({base64:b64});
    try{localStorage.setItem('apkSeen',(msg&&msg.dataset.up)||new Date().toISOString())}catch(x){}
    toast(res.status==='need_permission'?T('Allow "install unknown apps" for this app, then tap Update now again','ఈ యాప్‌కు "unknown apps ఇన్‌స్టాల్" అనుమతి ఇచ్చి, మళ్ళీ Update now నొక్కండి'):T('Tap Install on the next screen','తదుపరి స్క్రీన్‌లో Install నొక్కండి'),'')}
  catch(e){toast(T('Update failed','అప్‌డేట్ విఫలం'),String(e.message||e).slice(0,120),'bad')}
  b.disabled=false;b.textContent=keep}
