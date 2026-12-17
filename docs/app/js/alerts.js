/* ---------- in-app alerts ---------- */
let unread=0,alertsOn=false;try{alertsOn=localStorage.getItem('alerts')!='0'}catch(e){}   /* default ON: Telegram trade alerts are off (EOD report only), this is now the notification surface */
/* which strategies raise in-app alerts: null = default (Telegram basis, as before); array = the user's own choice */
const BASES=()=>Object.keys(NAMES).filter(k=>!k.endsWith('_wsl')),DEF_ALERT=['trade_score','fvg','ema_pb'];
const getAS=()=>{try{const a=JSON.parse(localStorage.getItem('alertSel')||'null');return Array.isArray(a)?a:null}catch(e){return null}};
const setAS=a=>{try{a===null?localStorage.removeItem('alertSel'):localStorage.setItem('alertSel',JSON.stringify(a))}catch(e){}try{window.pushSync&&window.pushSync()}catch(e){}};
const asOn=k=>(getAS()||DEF_ALERT).includes(String(k).replace(/_wsl$/,''));
const ntfyBase=()=>{try{return(localStorage.getItem('ntfyBase')||'').trim()}catch(e){return''}};
function beep(){/* knock-knock: two short wooden thuds (synthesised, no audio file) */
  try{const A=window.AudioContext||window.webkitAudioContext,a=new A();if(a.state==='suspended')a.resume();
    const knock=t=>{const o=a.createOscillator(),g=a.createGain();o.type='sine';o.frequency.setValueAtTime(240,t);o.frequency.exponentialRampToValueAtTime(85,t+.07);g.gain.setValueAtTime(.0001,t);g.gain.exponentialRampToValueAtTime(.9,t+.004);g.gain.exponentialRampToValueAtTime(.0001,t+.14);o.connect(g);g.connect(a.destination);o.start(t);o.stop(t+.16);
      const n=a.createBuffer(1,a.sampleRate*.03,a.sampleRate),d=n.getChannelData(0);for(let i=0;i<d.length;i++)d[i]=(Math.random()*2-1)*(1-i/d.length);const ns=a.createBufferSource(),f=a.createBiquadFilter(),ng=a.createGain();f.type='bandpass';f.frequency.value=1400;ns.buffer=n;ng.gain.value=.35;ns.connect(f);f.connect(ng);ng.connect(a.destination);ns.start(t)};
    const t0=a.currentTime+.02;knock(t0);knock(t0+.16);setTimeout(()=>{try{a.close()}catch(e){}},700)}catch(e){}}
function toast(title,body,kind,act){const el=document.createElement('div');el.className='toast '+(kind||'');el.innerHTML='<b>'+esc(title)+'</b>'+esc(body)+'<button class="tx" aria-label="Dismiss">✕</button>';const box=$('#toasts');while(box.children.length>=2)box.firstChild.remove();box.appendChild(el);
  let tm=setTimeout(()=>gone(0),7000),x0=null,y0=null,dx=0,dy=0,t0=0,moved=false;
  function gone(dir){clearTimeout(tm);if(!el.isConnected)return;el.style.transition='transform .2s ease-out,opacity .2s';el.style.transform=dir?`translateX(${dir*110}%)`:'translateY(-30px)';el.style.opacity='0';setTimeout(()=>el.remove(),200)}
  el.addEventListener('pointerdown',e=>{if(e.target.closest('.tx'))return;x0=e.clientX;y0=e.clientY;dx=dy=0;moved=false;t0=Date.now();clearTimeout(tm);el.style.transition='none';try{el.setPointerCapture(e.pointerId)}catch(x){}});
  el.addEventListener('pointermove',e=>{if(x0===null)return;dx=e.clientX-x0;dy=e.clientY-y0;if(Math.abs(dx)>6||Math.abs(dy)>6)moved=true;el.style.transform=`translate(${dx}px,${Math.min(0,dy)}px)`;el.style.opacity=String(Math.max(.25,1-Math.abs(dx)/260))});
  const end=()=>{if(x0===null)return;const v=Math.abs(dx)/Math.max(1,Date.now()-t0);x0=null;if(Math.abs(dx)>70||v>.6)gone(dx<0?-1:1);else if(dy<-40)gone(0);else{el.style.transition='transform .18s,opacity .18s';el.style.transform='';el.style.opacity='';tm=setTimeout(()=>gone(0),4000);if(!moved){gone(0);if(act){try{act()}catch(x){}}}}};
  el.addEventListener('pointerup',end);el.addEventListener('pointercancel',end);
  el.querySelector('.tx').onclick=e=>{e.stopPropagation();gone(0)}}
/* notification history (device only, last 50): every in-app alert and every tray notification still delivered when the app is opened */
const NLK='nlog';
function nlogGet(){try{return JSON.parse(localStorage.getItem(NLK)||'[]')}catch(e){return[]}}
function nlogAdd(title,body,kind,src,ts){try{const a=nlogGet(),t=ts||Date.now(),k=String(title)+'|'+String(body);
  if(a.some(x=>x.k===k&&Math.abs(x.t-t)<90000))return;a.unshift({t,k,title:String(title),body:String(body||''),kind:kind||'',src:src||'app'});localStorage.setItem(NLK,JSON.stringify(a.slice(0,50)));nbadge()}catch(e){}}
function nbadge(){const b=document.getElementById('bn');if(!b)return;let seen=0;try{seen=+localStorage.getItem('nlogSeen')||0}catch(e){}const n=nlogGet().filter(x=>x.t>seen).length;b.textContent=n>9?'9+':String(n);b.hidden=!n}
async function notifView(){try{localStorage.setItem('nlogSeen',String(Date.now()))}catch(e){}nbadge();const a=nlogGet();
  const f=t=>{const d=new Date(t+5.5*36e5),p=n=>String(n).padStart(2,'0');return p(d.getUTCDate())+'/'+p(d.getUTCMonth()+1)+' '+p(d.getUTCHours())+':'+p(d.getUTCMinutes())};
  view.innerHTML=`<div class="card"><div style="display:flex;justify-content:space-between;align-items:center"><b>🔔 ${T('Notifications','నోటిఫికేషన్లు')}</b>${a.length?`<button class="chip" id="nclr" style="padding:6px 10px;border-radius:16px">${T('Clear','క్లియర్')}</button>`:''}</div>
  <p class="mut" style="font-size:12px;margin:6px 0">${T('Alerts shown while the app was open, and phone notifications that were still in the tray when you opened the app. Last 50, kept on this phone only. Anything dismissed from the tray while the app was closed is not here; the Today and Days tabs hold the real record.','యాప్ తెరిచి ఉన్నప్పుడు వచ్చిన అలర్ట్‌లు, మరియు యాప్ తెరిచినప్పుడు ట్రేలో ఇంకా ఉన్న ఫోన్ నోటిఫికేషన్లు. చివరి 50, ఈ ఫోన్‌లో మాత్రమే. యాప్ మూసి ఉన్నప్పుడు ట్రే నుండి తీసేసినవి ఇక్కడ ఉండవు; నిజమైన రికార్డ్ Today మరియు Days ట్యాబ్‌లలో ఉంటుంది.')}</p>
  ${a.length?a.map(x=>`<div class="card" style="margin-top:8px;padding:10px"><div style="display:flex;justify-content:space-between;gap:8px"><b class="${x.kind==='bad'?'neg':x.kind==='ok'?'pos':''}">${esc(x.title)}</b><span class="mut" style="font-size:11.5px;white-space:nowrap">${f(x.t)}${x.src==='tray'?' · tray':''}</span></div><div class="mut" style="font-size:12.5px;white-space:pre-line;margin-top:4px">${esc(x.body)}</div></div>`).join(''):`<div class="mut" style="padding:14px 4px">${T('No notifications yet.','ఇంకా నోటిఫికేషన్లు లేవు.')}</div>`}</div>`}
document.addEventListener('click',e=>{if(e.target.closest('#bell')){tab='notif';scrollTo(0,0);render()}else if(e.target.closest('#nclr')){try{localStorage.removeItem(NLK)}catch(x){}notifView()}});
function notify(title,body,kind,act){nlogAdd(title,body,kind,'app');toast(title,body,kind,act);unread++;document.title='('+unread+') LKX';try{navigator.vibrate&&navigator.vibrate(120)}catch(e){}
  if(alertsOn){beep();try{if(window.Notification&&Notification.permission==='granted')(()=>{const nn=new Notification(title,{body,icon:'icon-192.png'});nn.onclick=()=>{try{window.focus();nn.close();act?act():openFromPush(null)}catch(e){}}})()}catch(e){}}}
document.addEventListener('visibilitychange',()=>{if(!document.hidden){unread=0;document.title='LKX'}});
async function enableAlerts(){try{if(window.Notification&&Notification.permission==='default')await Notification.requestPermission()}catch(e){}beep();toast(T('Alerts on','అలర్ట్‌లు ఆన్'),T('You will hear a beep and see a notification with entry, stop-loss and targets while this app is open.','యాప్ తెరిచి ఉన్నప్పుడు ఎంట్రీ, స్టాప్‌లాస్, టార్గెట్లతో బీప్ మరియు నోటిఫికేషన్ వస్తాయి.'))}
  
const MSG={T2_HIT:['Target 2 hit','ok'],T1_THEN_SL:['T1 hit, then stopped (neutral exit)','warn'],SL_HIT:['Stop-loss hit','bad'],T1_HIT_THEN_EOD:['T1 hit, closed at end of day','ok'],EOD_CLOSED:['Closed at end of day','']};
const lv=t=>{const g=k=>{const v=num(t[k]);return v==null?'—':v},e=num(t.tracked_entry_price)??num(t.alert_premium);return `Entry ${e==null?'—':e} · SL ${g('stop_loss')} · T1 ${g('target_1')} · T2 ${g('target_2')}`};

/* Bot health banner: red when a market is open but its runner has not saved state for a while (a hung / failed workflow). */
function hbUpdate(n,m){try{const el=$('#hb');if(!el)return;if(stale||bgPending>0||fastBoot){el.hidden=true;return}/* cached / offline data is not proof of a stuck bot */const ist=new Date(Date.now()+5.5*36e5),mins=ist.getUTCHours()*60+ist.getUTCMinutes(),wk=ist.getUTCDay(),wd=wk>0&&wk<6,msg=[];
  const nA=n&&n.date===istDate(0)?ageMin(n.s.last_run_at):null,mA=m&&m.date===istDate(0)?ageMin(m.s.last_run_at):null;
  if(wd&&mins>=560&&mins<=925&&nA!=null&&nA>15)msg.push('NSE '+nA+' min');
  if(wd&&mins>=545&&mins<=1420&&mA!=null&&mA>15)msg.push('MCX '+mA+' min');
  if(msg.length){el.hidden=false;el.innerHTML='⚠ <b>'+T('Bot may be stuck','బాట్ ఆగిపోయి ఉండవచ్చు')+'</b> · '+T('no update for ','అప్‌డేట్ లేదు: ')+msg.join(', ')+' · '+T('check GitHub Actions','GitHub Actions చూడండి')}else el.hidden=true}catch(e){}}
/* Push-driven fast path: keep the alert's trade, show it immediately and poll every 15 s for 3 min until the mirrored state has it. */
function pushTrade(n){try{const raw=n&&n.data&&n.data.trade;if(raw){const t=typeof raw==='string'?JSON.parse(raw):raw;if(t&&t.trade_id){let a=[];try{a=JSON.parse(localStorage.getItem('ptr')||'[]')}catch(e){}a=a.filter(x=>x&&x.trade_id!==t.trade_id&&Date.now()-Date.parse(x.alert_time)<864e5);a.push(t);localStorage.setItem('ptr',JSON.stringify(a.slice(-20)))}}
  let k=0;const go=()=>{if(tab=='today'&&!document.hidden)render();pollAlerts();if(++k<12)setTimeout(go,15000)};go()}catch(e){}}
/* tap on a phone notification (or the in-page one): open the app on Today and show that trade */
function openFromPush(n){let t=null;try{const raw=n&&n.data&&n.data.trade;if(raw)t=typeof raw==='string'?JSON.parse(raw):raw}catch(e){}
  if(t&&t.trade_id)pushTrade(n);
  if(n&&n.data&&n.data.open==='info'){tab='info';IFX.seg=(n.data.kind==='summary')?'summary':'events';IFX.loaded=false;try{localStorage.setItem('v',tab)}catch(e){}scrollTo(0,0);render();return}
  tab='today';try{localStorage.setItem('v',tab)}catch(e){}try{ui.mkt='NSE';CFG.mkt='NSE'}catch(e){}scrollTo(0,0);render();
  if(t&&t.trade_id){const m0={...t,status:t.status||'WAITING_ENTRY',_src:'NSE',_live:true};m0._s=m0.status;m0._lot=LOTS[m0.symbol];
    const tryOpen=k=>{const f=(window._tt||[]).find(x=>x.trade_id===t.trade_id);if(f||k>=3){try{openTrade(adaptToday(f||m0))}catch(e){}}else setTimeout(()=>tryOpen(k+1),600)};setTimeout(()=>tryOpen(0),800)}}
/* in-app toasts only while a market session can be running; opening the app on a weekend or after hours must not replay the last session's updates as 'new' (they stay in the bell history/Today) */
/* in-app toasts only while that market is open (NSE 09:10-15:50, MCX 09:10-23:59 IST, Mon-Fri); end-of-day closing updates after the bell are not toasts - the Today / Days tabs hold them */
function pollLiveHrs(src){const d=new Date(Date.now()+5.5*3600e3),w=d.getUTCDay(),mi=d.getUTCHours()*60+d.getUTCMinutes();return w>=1&&w<=5&&mi>=9*60+10&&mi<=(src==='MCX'?23*60+59:15*60+50)}
/* tapping an in-app toast opens what it is about: the trade for a single alert, the notification list for a batch */
function goTrade(c){if(c.src==='MCX'){tab='today';try{ui.mkt='MCX';CFG.mkt='MCX'}catch(e){}scrollTo(0,0);render();return}openFromPush({data:{trade:c.t}})}
function goNotifs(){tab='notif';scrollTo(0,0);render()}
async function pollAlerts(){try{
  stale=false;const [n,m]=await Promise.all([loadState(''),loadState('mcx/')]);const cur={};hbUpdate(n,m);
  const add=(src,o,live)=>Object.values(o||{}).forEach(t=>{if(!t.trade_id)return;if(asOn(t.strategy))cur[t.trade_id]={st:stat(t),t,src}});
  if(n){add('NSE',n.s.trades,true);['shadow_trades','fib_pivot_shadow_trades','orb_pivot_shadow_trades','sweep_shadow_trades','rfp_shadow_trades','lab_shadow_trades'].forEach(k=>add('NSE',n.s[k],false))}
  if(m)add('MCX',m.s.mcx_shadow_trades,false);
  let prev=null;try{prev=JSON.parse(localStorage.getItem('seen')||'null')}catch(e){}
  const day=(n||m||{}).date;if(prev&&prev.day===day&&day===istDate(0)){const ev=[];for(const [id,c] of Object.entries(cur)){if(!pollLiveHrs(c.src))continue;const o=prev.m[id],lab=`${c.t.symbol} ${c.t.strike||''} ${c.t.direction} · ${nm(c.t.strategy)}`;
      if(o===undefined&&c.st!=='NOT_ENTERED')ev.push(['New alert · '+c.src,lab,c,'']);
      else if(o!==undefined&&o!==c.st&&MSG[c.st])ev.push([MSG[c.st][0]+' · '+c.src,lab,c,MSG[c.st][1]])}
    if(Date.now()-(window.__pushSeen||0)<180000){/* the phone push already toasted this moment */}
    else if(ev.length<=2)ev.forEach(e=>notify(e[0],e[1]+'\n'+lv(e[2].t),e[3],()=>goTrade(e[2])));
    else notify(ev.length+' '+T('new updates','కొత్త అప్‌డేట్‌లు'),ev.slice(0,3).map(e=>e[1]).join('\n')+'\n'+T('Open Today for entry / SL / targets','ఎంట్రీ / SL / టార్గెట్ల కోసం Today తెరవండి'),'',goNotifs)}
  try{localStorage.setItem('seen',JSON.stringify({day,m:Object.fromEntries(Object.entries(cur).map(([k,v])=>[k,v.st]))}))}catch(e){}
  }catch(e){}}

