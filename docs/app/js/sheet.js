/* ---------- trade detail sheet (bottom sheet, ~78% height) ---------- */
const STL=()=>({T2_HIT:[T('Target 2 hit','టార్గెట్ 2 హిట్'),'ok'],T1_HIT_THEN_EOD:[T('T1 hit, closed at EOD','T1 హిట్, EOD వద్ద క్లోజ్'),'ok'],SL_HIT:[T('Stop-loss hit','స్టాప్-లాస్ హిట్'),'bad'],T1_THEN_SL:[T('T1 hit, then stopped (neutral)','T1 తర్వాత SL (న్యూట్రల్)'),'warn'],EOD_CLOSED:[T('Closed at EOD','EOD వద్ద క్లోజ్'),'mut'],NOT_ENTERED:[T('Never entered','ఎంట్రీ కాలేదు'),'mut'],T1_HIT:[T('Open · T1 hit','ఓపెన్ · T1 హిట్'),'live'],OPEN:[T('Open','ఓపెన్'),'live']});
function tmFrom(t){const e=t.e;const fin=/^(T2_HIT|SL_HIT|T1_THEN_SL|T1_HIT_THEN_EOD|EOD_CLOSED)$/.test(t.status);t.fin=fin;
  if(t.exitPx==null&&fin&&e!=null){t.exitPx=t.status==='T2_HIT'?t.t2:t.status==='SL_HIT'?t.sl:(t.pct!=null?+(e*(1+t.pct/100)).toFixed(2):null)}
  return t}
function adaptLedger(r){return tmFrom({kind:'L',id:r.id,sym:r.sym,strike:r.strike,dir:r.dir,mkt:r.mkt,strat:r.strat,date:r.date,status:r.status,e:r.entry,sl:r.sl,t1:r.t1p,t2:r.t2,lot:r.lot,pnl:r.inr,pct:r.pct,real:r.real,alertT:r.hh,entT:(r.entT||'').slice(11,16),t1Hit:r.t1,exitT:(r.exitT||'').slice(11,16),hold:r.hold,mfe:r.mfe,mae:r.mae,spread:r.spread,spot:r.spot,score:r.score,grade:r.grade,delay:r.delay})}
function adaptToday(t){const e=num(t.tracked_entry_price)??num(t.alert_premium),st=t._s,fin=/^(T2_HIT|SL_HIT|T1_THEN_SL|T1_HIT_THEN_EOD|EOD_CLOSED)$/.test(st),last=num(t.last_price);
  const m={kind:'T',ner:t.not_entered_reason,id:t.trade_id,sym:t.symbol,strike:t.strike,dir:t.direction,mkt:t._src,strat:t.strategy,date:(t.alert_time||'').slice(0,10),status:st,e,sl:num(t.stop_loss),sl0:num(t.initial_stop_loss),t1:num(t.target_1),t2:num(t.target_2),lot:t._lot,pnl:t._est,pct:e&&t._est!=null&&t._lot?t._est/(e*t._lot)*100:null,alertT:hhmm(t.alert_time),entT:t.actual_entry_time?hhmm(t.actual_entry_time):'',t1Hit:!!t.t1_hit_time||/T1/.test(st),t1T:t.t1_hit_time?hhmm(t.t1_hit_time):'',exitT:(t.t2_hit_time||t.sl_hit_time)?hhmm(t.t2_hit_time||t.sl_hit_time):'',mfe:num(t.max_favorable_pct),mae:num(t.max_adverse_pct),hi:num(t.highest_since_entry),lo:num(t.lowest_since_entry),spread:num(t.spread_pct),spot:num(t.spot_price),now:fin?null:last,ghost:t.ghost_view&&t.ghost_view.result,planned:t.alert_premium,alertAge:ageMin(t.alert_time),exp:t.expiry,prem:num(t.alert_premium)};
  m.exitPx=fin?(st==='T2_HIT'?m.t2:/SL_HIT|T1_THEN_SL/.test(st)?m.sl:(num(t.eod_last_price)??last)):null;m.fin=fin;return m}
function ladder(m){const v=[m.sl,m.e,m.t1,m.t2,m.exitPx,m.now].filter(x=>x!=null);if(m.e==null||m.sl==null||v.length<3)return'';
  const lo=Math.min(...v),hi=Math.max(...v),sp=(hi-lo)||1,P=x=>((x-lo)/sp*100).toFixed(1);
  const mk=(x,c,lab,cls)=>x==null?'':`<i class="mk ${cls||''}" style="left:${P(x)}%;background:${c}" title="${lab}"></i>`;
  const flag=(x,lab,c)=>x==null?'':`<span class="fl" style="left:${P(x)}%;color:${c}"><b>${lab}</b></span>`;
  const px=m.exitPx!=null?m.exitPx:m.now,pc=px!=null&&px>=m.e?'var(--ok)':'var(--bad)';
  return `<div class="lad"><div class="lt">${flag(px,m.exitPx!=null?T('Exit','ఎగ్జిట్'):T('Now','ఇప్పుడు'),pc)}</div><div class="lb"><u class="rz" style="left:${P(m.sl)}%;width:${(P(m.e)-P(m.sl)).toFixed(1)}%"></u>${m.t2!=null?`<u class="gz" style="left:${P(m.e)}%;width:${(P(m.t2)-P(m.e)).toFixed(1)}%"></u>`:''}${mk(m.sl,'var(--bad)','SL')}${mk(m.e,'var(--acc)','Entry')}${mk(m.t1,'var(--ok)','T1')}${mk(m.t2,'var(--ok)','T2')}${px!=null?`<i class="mk px" style="left:${P(px)}%;background:var(--fg);border-color:${pc}"></i>`:''}</div>
  <div class="ll"><span class="neg">SL${m.sl0!=null&&m.sl0<m.e&&m.sl>=m.e?'<i title="trailed">↑</i>':''}<b>${m.sl}</b></span><span>${T('Entry','ఎంట్రీ')}<b>${m.e}</b></span><span class="pos">T1<b>${m.t1??'—'}</b></span><span class="pos">T2<b>${m.t2??'—'}</b></span></div></div>`}
function timeline(m){const S=STL(),[lab,kind]=S[m.status]||[String(m.status).replace(/_/g,' '),'mut'],st=[];
  st.push({c:'ok',h:T('Signal alerted','సిగ్నల్ వచ్చింది'),d:[m.planned!=null?T('premium ','ప్రీమియం ')+m.planned:'',m.spot!=null?T('spot ','స్పాట్ ')+m.spot:''].filter(Boolean).join(' · '),t:m.alertT});
  if(m.status==='NOT_ENTERED'){st.push({c:'mut',h:T('Never entered','ఎంట్రీ కాలేదు'),d:NEWHY(m.ner)||T('Price did not reach the entry level','ధర ఎంట్రీ లెవెల్ చేరలేదు'),t:''});return st}
  if(!m.entT&&!m.fin&&m.status!=='OPEN'&&m.status!=='T1_HIT'){st.push({c:'wait',h:T('Waiting for entry','ఎంట్రీ కోసం వేచి ఉంది'),d:m.e!=null?T('entry level ','ఎంట్రీ లెవెల్ ')+m.e:'',t:''});return st}
  st.push({c:'ok',h:T('Entered','ఎంట్రీ అయింది'),d:m.e!=null?T('at ','ధర ')+m.e+(m.lot?` · ${m.lot} ${T('qty (1 lot)','క్వాంటిటీ (1 లాట్)')}`:''):'',t:m.entT});
  if(m.t1Hit&&m.status!=='SL_HIT'||m.status==='T1_THEN_SL')st.push({c:'ok',h:T('Target 1 reached','టార్గెట్ 1 చేరింది'),d:m.t1!=null?T('at ','ధర ')+m.t1:'',t:m.t1T||''});
  if(m.fin)st.push({c:kind,h:lab,d:[m.exitPx!=null?T('exit ','ఎగ్జిట్ ')+m.exitPx:'',m.hold!=null?T('held ','హోల్డ్ ')+m.hold+' min':''].filter(Boolean).join(' · '),t:m.exitT});
  else st.push({c:'live',h:lab,d:m.now!=null?T('price now ','ప్రస్తుత ధర ')+m.now:'',t:''});
  return st}
let TS=null;
function closeTrade(fromPop){const sh=$('#tsheet');if(!sh)return;sh.classList.add('out');document.body.classList.remove('noscroll');setTimeout(()=>sh.remove(),180);TS=null;if(!fromPop&&history.state&&history.state.ts){try{history.back()}catch(e){}}}
function openTrade(m){if(!m)return;const old=$('#tsheet');if(old)old.remove();TS=m;const S=STL(),[lab,kind]=S[m.status]||[String(m.status).replace(/_/g,' '),'mut'];
  const hiP=m.hi!=null?m.hi:(m.e!=null&&m.mfe!=null?m.e*(1+m.mfe/100):null),loP=m.lo!=null?m.lo:(m.e!=null&&m.mae!=null?m.e*(1+m.mae/100):null),trailed=m.e!=null&&m.sl!=null&&m.sl0!=null&&m.sl0<m.e&&m.sl>=m.e,oddSL=m.e!=null&&m.sl!=null&&m.sl>=m.e&&!trailed,risk=m.e!=null&&m.sl!=null&&m.lot&&!oddSL?(m.e-(trailed?m.sl0:m.sl))*m.lot:null,rew=m.e!=null&&m.t2!=null&&m.lot?(m.t2-m.e)*m.lot:null,rr=risk&&rew?rew/risk:null,cap=m.e!=null&&m.lot?m.e*m.lot:null;
  const kv=(l,v,c)=>`<div><small>${l}</small><b class="${c||''}">${v}</b></div>`;
  const el=document.createElement('div');el.id='tsheet';
  el.innerHTML=`<div class="tbd" data-tclose></div><div class="tsh" role="dialog" aria-label="${esc(m.sym)} ${esc(m.strike)} ${esc(m.dir)}"><div class="tgrab" data-tdrag><i></i></div><div class="tbar" data-tdrag><button class="sh-x" data-tclose aria-label="${T('Close','మూసివేయి')}">✕</button><b>${T('Trade details','ట్రేడ్ వివరాలు')}</b><span></span></div>
  <div class="tin"><div class="th"><div><h2>${esc(m.sym)} ${esc(String(m.strike).replace(/\.0$/,''))} <span class="cp ${m.dir==='CE'?'ce':'pe'}">${esc(m.dir)}</span></h2><div class="tsub">${esc(nm(m.strat))} · ${esc(m.mkt)} · ${esc(fmtD(m.date))}</div></div><span class="pill ${kind}">${esc(lab)}</span></div>
  <div class="tpl"><div><small>${m.fin?T('Result · 1 lot','ఫలితం · 1 లాట్'):T('Right now · 1 lot','ప్రస్తుతం · 1 లాట్')}</small><b class="${cl(m.pnl)}">${m.pnl==null?'—':rs(m.pnl)}</b></div>${m.pct!=null?`<div class="tpc ${cl(m.pct)}">${pct(m.pct)}</div>`:''}</div>
  ${ladder(m)}
  <h4>${T('Trade journey','ట్రేడ్ ప్రయాణం')}</h4><ol class="tl">${timeline(m).map(s=>`<li class="${s.c}"><i></i><div><b>${esc(s.h)}</b>${s.d?`<span>${esc(s.d)}</span>`:''}${s.t?`<em>${esc(s.t)}</em>`:''}</div></li>`).join('')}</ol>
  <h4>${T('Numbers','లెక్కలు')}</h4><div class="tkv">${kv(T('Capital (1 lot)','మూలధనం (1 లాట్)'),cap!=null?'₹'+f0(cap):'—')}${kv(T('Risk','రిస్క్'),risk!=null?'₹'+f0(risk):'—','neg')}${kv(T('Max reward','గరిష్ట లాభం'),rew!=null?'₹'+f0(rew):'—','pos')}${kv(T('Reward : risk','లాభం : రిస్క్'),rr?rr.toFixed(1)+' : 1':'—')}${kv(T('High after entry','ఎంట్రీ తర్వాత హై'),hiP!=null?'₹'+hiP.toFixed(2)+(m.mfe!=null?' ('+pct(m.mfe)+')':''):'—','pos')}${kv(T('Low after entry','ఎంట్రీ తర్వాత లో'),loP!=null?'₹'+loP.toFixed(2)+(m.mae!=null?' ('+pct(m.mae)+')':''):'—','neg')}${kv(T('Spread','స్ప్రెడ్'),m.spread!=null?m.spread+'%':'—')}${m.real!=null?kv(T('Realistic P&L','వాస్తవిక P&L'),rs(m.real),cl(m.real)):kv(T('Lot size','లాట్ సైజ్'),m.lot??'—')}</div>
  ${trailed?`<p class="tnote">${T('Stop-loss was trailed up to your entry price (break-even) after the trade moved in your favour. Original stop-loss was '+m.sl0+', so the starting risk was '+'₹'+f0((m.e-m.sl0)*(m.lot||0))+'.','ట్రేడ్ మన వైపు కదిలాక స్టాప్-లాస్ ఎంట్రీ ధరకు (బ్రేక్-ఈవెన్) పైకి జరిగింది. అసలు స్టాప్-లాస్ '+m.sl0+', కాబట్టి మొదటి రిస్క్ '+'₹'+f0((m.e-m.sl0)*(m.lot||0))+'.')}</p>`:''}
  ${oddSL?`<p class="tnote" style="border-left:3px solid var(--warn);padding-left:8px">${T('Entry price was already below the stop-loss, so this paper trade was stopped at once and its result is not realistic. A real stop order would have filled near the entry price.','ఎంట్రీ ధర అప్పటికే స్టాప్-లాస్ కంటే తక్కువ, కాబట్టి ఈ పేపర్ ట్రేడ్ వెంటనే స్టాప్ అయింది; ఈ ఫలితం వాస్తవికం కాదు. నిజమైన స్టాప్ ఆర్డర్ ఎంట్రీ ధర దగ్గరే ఫిల్ అయ్యేది.')}</p>`:''}
  ${m.ghost?`<p class="tnote">${T('Direction check','దిశ పరీక్ష')}: <b>${{T1_FIRST:T('right','సరైనది'),SL_FIRST:T('wrong','తప్పు'),BOTH:T('unclear','స్పష్టంగా లేదు'),NEITHER:T('no move','కదలిక లేదు')}[m.ghost]||''}</b></p>`:''}
  <p class="tnote">${T('Paper (shadow) trade for education. P&L is simulated, 1 lot.','పేపర్ (షాడో) ట్రేడ్, విద్య కోసం. P&L సిమ్యులేషన్, 1 లాట్.')}</p></div>
  <div class="tft"><button class="btn2" data-tstrat>${T('Strategy trades','స్ట్రాటజీ ట్రేడ్లు')}</button>${!m.fin&&m.kind==='T'&&m.exp&&m.mkt!=='MCX'?`<button class="btn2" data-tord>${T('Place order','ఆర్డర్')}</button>`:''}<button class="btn2 pri" data-tclose>${T('Done','పూర్తి')}</button></div></div>`;
  document.body.appendChild(el);document.body.classList.add('noscroll');try{history.pushState({ts:1},'')}catch(e){}trText(el);
  requestAnimationFrame(()=>el.classList.add('in'))}
document.addEventListener('click',e=>{
  if(e.target.closest('#tsheet')){if(e.target.closest('[data-tclose]')){closeTrade();return}if(e.target.closest('[data-tord]')&&TS){const m=TS;closeTrade();bkTicket(m);return}if(e.target.closest('[data-tstrat]')&&TS){const k=TS.strat;closeTrade();ui.strat=k;ui.per='all';ui.sym='ALL';tab='strat';try{localStorage.setItem('v',tab)}catch(x){}scrollTo(0,0);render()}return}
  const sm=e.target.closest('summary[data-ti]');if(sm){e.preventDefault();const t=(window._tt||[])[+sm.dataset.ti];if(t)openTrade(adaptToday(t));return}
  const r=e.target.closest('[data-tid]');if(r){const id=r.dataset.tid;const row=(cache.t||[]).find(x=>x.id===id);if(row)openTrade(adaptLedger(row))}});
document.addEventListener('keydown',e=>{if(e.key==='Escape'&&$('#tsheet'))closeTrade();if((e.key==='Enter'||e.key===' ')&&e.target.matches&&e.target.matches('[data-tid]')){e.preventDefault();e.target.click()}});
window.addEventListener('popstate',()=>{if($('#tsheet'))closeTrade(true)});
/* trade sheet: drag the handle/header up to expand, down to shrink, far down to close (3 snap heights) */
(function(){let y0=null,dy=0,sh=null,h0=0;const H=()=>({half:Math.round(innerHeight*.55),def:Math.min(Math.round(innerHeight*.9),820),full:Math.round(innerHeight*.96)});
  const snapTo=(s,k)=>{const h=H();s.dataset.snap=k;s.style.transition='';s.style.transform='';s.style.height=h[k]+'px'};
  document.addEventListener('touchstart',e=>{const g=e.target.closest('[data-tdrag],.th');if(e.target.closest('button'))return;const s=e.target.closest('.tsh');if(g&&s){sh=s;y0=e.touches[0].clientY;dy=0;h0=s.getBoundingClientRect().height;s.style.transition='none'}},{passive:true});
  document.addEventListener('touchmove',e=>{if(y0===null)return;dy=e.touches[0].clientY-y0;const h=H(),nh=Math.max(h.half*.8,Math.min(h.full,h0-dy));sh.style.height=nh+'px';if(h0-dy<h.half*.8)sh.style.transform='translateY('+(h.half*.8-(h0-dy))+'px)'},{passive:true});
  document.addEventListener('touchend',()=>{if(y0===null)return;const s=sh,cur=s.dataset.snap||'def',h=H(),eh=h0-dy;y0=null;
    if(eh<h.half*.8-60){closeTrade();return}
    const order=['half','def','full'],dist=k=>Math.abs(h[k]-eh);let k=order.reduce((a,b)=>dist(b)<dist(a)?b:a);
    if(Math.abs(dy)>40&&k===cur){k=order[Math.max(0,Math.min(2,order.indexOf(cur)+(dy<0?1:-1)))]}
    snapTo(s,k)},{passive:true})})();

/* picker + order-ticket sheets: grab handle / header drags the sheet; pull down to dismiss, pull up to open fully (same feel as the trade sheet) */
(function(){let y0=null,dy=0,sh=null,t0=0;
  document.addEventListener('touchstart',e=>{const g=e.target.closest('[data-sdrag]');if(!g||e.target.closest('button'))return;const s=g.closest('#sheet .sh');if(!s)return;sh=s;y0=e.touches[0].clientY;dy=0;t0=Date.now();s.style.animation='none';s.style.transition='none'},{passive:true});
  document.addEventListener('touchmove',e=>{if(y0===null)return;dy=e.touches[0].clientY-y0;sh.style.transform=dy>0?'translateY('+dy+'px)':'';if(dy<0)sh.style.maxHeight=Math.min(innerHeight*.94,sh.getBoundingClientRect().height-dy)+'px'},{passive:true});
  document.addEventListener('touchend',()=>{if(y0===null)return;const s=sh,v=dy/Math.max(1,Date.now()-t0);y0=null;
    if(dy>110||(dy>40&&v>.6)){s.style.transition='transform .2s ease';s.style.transform='translateY(100%)';setTimeout(()=>{const b=s.parentNode.querySelector('.sh-bd');b&&b.click()},190);return}
    s.style.transition='transform .2s ease';s.style.transform='';if(dy<-40)s.style.maxHeight='94dvh'},{passive:true})})();
