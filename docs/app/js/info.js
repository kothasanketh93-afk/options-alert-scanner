/* Info tab (2026-12): information only, NOT trading signals and independent of the scanner.
   Events (results, board meetings, corporate actions, expiries, macro dates), post-market Summary, Watchlist, Learn.
   Data: info/events.json and info/summary.json (R2, written by their own GitHub workflows). Watchlist: /api/watchlist (+ phone copy). */
const IFX={seg:'events',ev:null,sm:null,loaded:false,t:0,wl:null,more:{},learn:{v:'home',m:0,l:0,ans:{},q:''}};
const WLK='lkx_wl_v1',LRK='lkx_learn_v1';
const wlLocal=()=>{try{return JSON.parse(localStorage.getItem(WLK)||'[]')}catch(e){return[]}};
const wlSaveLocal=a=>{try{localStorage.setItem(WLK,JSON.stringify(a))}catch(e){}};
async function infoLoad(force){
  if(IFX.loaded&&!force&&Date.now()-IFX.t<6e5)return;
  const g=async p=>{try{return await get(p)}catch(e){return null}};
  const [ev,sm]=await Promise.all([g('info/events.json'),g('info/summary.json')]);
  IFX.ev=ev;IFX.sm=sm;IFX.loaded=true;IFX.t=Date.now();
  IFX.wl=wlLocal();
  try{const r=await fetch('/api/watchlist',{cache:'no-store'});if(r.ok){const j=await r.json();if(Array.isArray(j.symbols)){const merged=[...new Set([...j.symbols,...IFX.wl])];IFX.wl=merged;wlSaveLocal(merged);if(merged.length!==j.symbols.length)infoWlPush(merged)}}}catch(e){}
}
async function infoWlPush(list){wlSaveLocal(list);try{const r=await fetch('/api/watchlist',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({symbols:list})});return r.ok}catch(e){return false}}
const wlSet=()=>new Set(IFX.wl||[]);
const infoNf=(n,d=2)=>n==null?'—':Number(n).toLocaleString('en-IN',{minimumFractionDigits:d,maximumFractionDigits:d});
const infoDate=s=>{const d=new Date(s+'T00:00:00Z');return d.toLocaleDateString('en-GB',{weekday:'short',day:'numeric',month:'short',timeZone:'UTC'})};
const infoIstToday=()=>new Date(Date.now()+5.5*36e5).toISOString().slice(0,10);
async function infoView(){
  await infoLoad(false);
  const seg=IFX.seg,tabs=[['events',T('Events','ఈవెంట్లు')],['summary',T('Summary','సమ్మరీ')],['watch',T('Watchlist','వాచ్‌లిస్ట్')],['learn',T('Learn','నేర్చుకో')]];
  view.innerHTML=`<div class="inf-note">${T('Information only, not trading signals.','సమాచారం మాత్రమే, ట్రేడింగ్ సిగ్నల్స్ కాదు.')}</div><div class="bk-seg">${tabs.map(([k,l])=>`<button class="bk-c" data-inf="${k}" aria-pressed="${seg===k}">${l}</button>`).join('')}</div><div id="inf-body"></div>`;
  ({events:infoEvents,summary:infoSummary,watch:infoWatch,learn:infoLearn}[seg])();
}
function infoItem(x,wl,kind){
  const star=wl.has(x.symbol);
  const tag=kind==='act'?`<span class="bk-pill">${x.type==='ex'?'ex-date':'record'}</span>`:(x.results?`<span class="bk-pill inf-res">${T('results','ఫలితాలు')}</span>`:`<span class="bk-pill">${T('board','బోర్డ్')}</span>`);
  const sub=kind==='act'?x.subject:x.purpose;
  return `<div class="inf-it${star?' inf-star':''}"><div class="bk-row"><b>${star?'★ ':''}${esc(x.symbol)}${x.fno?` <small class="mut">F&amp;O${x.lot?' · '+T('lot','లాట్')+' '+x.lot:''}</small>`:''}</b>${tag}</div><div class="bk-sub">${esc(x.company&&x.company!==x.symbol?x.company+' · ':'')}${esc(sub||'')}</div>${x.fno&&x.results?`<div class="bk-sub inf-iv">${T('Option IV is usually high before results and drops after (IV crush). See Learn › IV & Vega.','ఫలితాల ముందు option IV ఎక్కువగా ఉండి, తర్వాత పడిపోతుంది (IV crush). Learn › IV & Vega చూడు.')}</div>`:''}</div>`;
}
function infoDay(d,wl,title,open){
  const rows=(arr,kind,key)=>{if(!arr.length)return '';const first=[...arr].sort((a,b)=>(wl.has(b.symbol)-wl.has(a.symbol)));const lim=open?12:6,id=d.date+key,more=IFX.more[id];const show=more?first:first.slice(0,lim);
    return show.map(x=>infoItem(x,wl,kind)).join('')+(first.length>show.length?`<button class="inf-more" data-more="${id}">${T('Show all','అన్నీ చూపు')} ${first.length}</button>`:'')};
  const chips=[...(d.expiry||[]).map(e=>`<span class="inf-chip inf-exp">${esc(e.name)} ${e.monthly?'monthly':'weekly'} expiry</span>`),...(d.macro||[]).map(m=>`<span class="inf-chip inf-mac" title="${esc(m.note||'')}">${esc(m.title)}</span>`)].join('');
  const sections=(d.results.length?`<div class="inf-h">${T('Results','ఫలితాలు')} · ${d.results.length}</div>`+rows(d.results,'co',':r'):'')+(d.boards.length?`<div class="inf-h">${T('Board meetings','బోర్డ్ మీటింగ్‌లు')} · ${d.boards.length}</div>`+rows(d.boards,'co',':b'):'')+(d.actions.length?`<div class="inf-h">${T('Dividends, splits, record dates','డివిడెండ్, స్ప్లిట్, రికార్డ్ డేట్లు')} · ${d.actions.length}</div>`+rows(d.actions,'act',':a'):'');
  const empty=!sections&&!chips&&!d.holiday;
  return `<div class="card inf-day"><div class="bk-row"><b>${title}</b><small class="mut">${infoDate(d.date)}</small></div>${d.holiday?`<div class="inf-hol">${T('Market closed','మార్కెట్ సెలవు')}: ${esc(d.holiday)}</div>`:(!d.trading?`<div class="inf-hol">${T('Weekend: market closed','వారాంతం: మార్కెట్ సెలవు')}</div>`:'')}${chips?`<div class="inf-chips">${chips}</div>`:''}${sections}${empty?`<div class="mut" style="font-size:12.5px;margin-top:6px">${T('Nothing listed.','ఏమీ లేదు.')}</div>`:''}</div>`;
}
function infoEvents(){
  const b=document.getElementById('inf-body'),ev=IFX.ev,wl=wlSet();
  if(!ev||!Array.isArray(ev.days)){b.innerHTML=`<div class="card mut">${T('No event data yet. It is prepared every weekday evening around 8 PM IST (and on first run). Pull to refresh later.','ఈవెంట్ డేటా ఇంకా లేదు. ప్రతి వారపు రోజు సాయంత్రం సుమారు 8 PM IST కి తయారవుతుంది.')}</div>`;return}
  const today=infoIstToday(),nxt=ev.next_trading_day;
  const byDate=Object.fromEntries(ev.days.map(d=>[d.date,d]));
  const out=[];
  const td=byDate[today];if(td)out.push(infoDay(td,wl,T('Today','ఈ రోజు'),true));
  const nd=byDate[nxt];if(nd&&nxt!==today)out.push(infoDay(nd,wl,(new Date(nxt)-new Date(today))/864e5===1?T('Tomorrow','రేపు'):T('Next trading day','తదుపరి ట్రేడింగ్ రోజు'),true));
  const rest=ev.days.filter(d=>d.date>today&&d.date!==nxt&&d.date<=new Date(Date.parse(today)+7*864e5).toISOString().slice(0,10));
  const wkSkip=rest.filter(d=>!d.trading&&!d.holiday&&!(d.macro||[]).length);
  rest.filter(d=>!wkSkip.includes(d)).forEach(d=>out.push(infoDay(d,wl,T('This week','ఈ వారం'),false)));
  const stale=ev.generated&&(Date.now()-Date.parse(ev.generated))>4*864e5;
  b.innerHTML=`<div class="mut inf-gen">${T('Updated','అప్‌డేట్')}: ${esc((ev.generated||'').replace('T',' ').slice(0,16))} IST${stale?` · <span class="neg">${T('old data','పాత డేటా')}</span>`:''}${ev.sources&&!ev.sources.nse_calendar&&!ev.sources.nse_board?` · <span class="neg">${T('NSE data was not available','NSE డేటా అందలేదు')}</span>`:''}</div>${out.join('')||`<div class="card mut">${T('Nothing in the next week.','వచ్చే వారంలో ఏమీ లేదు.')}</div>`}`;
}
function infoWatchQuotes(){
  const q=(IFX.sm&&IFX.sm.watch)||{},wl=IFX.wl||[],rows=wl.filter(x=>q[x]);
  if(!rows.length)return '';
  return `<div class="card"><b>${T('Your watchlist · last close','నీ వాచ్‌లిస్ట్ · చివరి క్లోజ్')}</b>`+rows.map(x=>`<div class="bk-row inf-mv"><b>${esc(x)}</b><span>${infoNf(q[x].ltp)} <span class="${(q[x].pct||0)>=0?'pos':'neg'}">${q[x].pct==null?'':(q[x].pct>=0?'+':'')+infoNf(q[x].pct)+'%'}</span></span></div>`).join('')+`</div>`;
}
function infoSummary(){
  const b=document.getElementById('inf-body'),s=IFX.sm;
  if(!s||!Array.isArray(s.indices)){b.innerHTML=`<div class="card mut">${T('No summary yet. It is prepared on weekdays around 4 PM IST after the market closes.','సమ్మరీ ఇంకా లేదు. వారపు రోజుల్లో మార్కెట్ ముగిశాక సుమారు 4 PM IST కి తయారవుతుంది.')}</div>`;return}
  const old=s.date!==infoIstToday();
  const idx=s.indices.map(i=>`<div class="inf-idx"><small class="mut">${esc(i.name)}</small><b>${infoNf(i.last)}</b><span class="${(i.pct||0)>=0?'pos':'neg'}">${i.pct==null?'—':(i.pct>=0?'+':'')+infoNf(i.pct)+'%'}</span></div>`).join('');
  const mv=(a,t)=>`<div class="inf-h">${t}</div>`+(a||[]).map(m=>`<div class="bk-row inf-mv"><b>${esc(m.symbol)}</b><span>${infoNf(m.ltp)} <span class="${m.pct>=0?'pos':'neg'}">${m.pct>=0?'+':''}${infoNf(m.pct)}%</span></span></div>`).join('');
  b.innerHTML=`<div class="card"><div class="bk-row"><b>${T('Market close','మార్కెట్ క్లోజ్')} · ${infoDate(s.date)}</b>${old?`<span class="bk-pill">${T('last session','చివరి సెషన్')}</span>`:''}</div><div class="inf-idxs">${idx}</div>${s.advances!=null?`<div class="bk-sub">${T('Nifty 50 advances / declines','Nifty advances / declines')}: <span class="pos">${s.advances}</span> / <span class="neg">${s.declines}</span></div>`:''}</div><div class="card">${mv(s.gainers,T('Top 5 gainers (Nifty 50)','టాప్ 5 గెయినర్స్ (Nifty 50)'))}${mv(s.losers,T('Top 5 losers (Nifty 50)','టాప్ 5 లూజర్స్ (Nifty 50)'))}</div><div class="mut inf-gen">${T('Source','సోర్స్')}: ${esc(s.source||'')} · ${esc((s.generated||'').replace('T',' ').slice(0,16))} IST</div>`;
  b.insertAdjacentHTML('beforeend',infoWatchQuotes());
}
function infoWatch(){
  const b=document.getElementById('inf-body'),wl=IFX.wl||[],ev=IFX.ev;
  const up=[];if(ev&&ev.days)for(const d of ev.days)for(const x of [...d.results,...d.boards,...d.actions])if(wl.includes(x.symbol))up.push({d:d.date,x,t:x.results?'results':x.type?(x.type==='ex'?'ex-date':'record date'):'board meeting'});
  b.innerHTML=`<div class="card"><b>${T('Your watchlist','నీ వాచ్‌లిస్ట్')}</b><div class="bk-sub">${T('NSE symbols (e.g. TCS, RELIANCE, HDFCBANK). Their results and events show first, highlighted with ★, and in the evening push.','NSE సింబల్స్ (ఉదా. TCS, RELIANCE, HDFCBANK). వీటి ఫలితాలు/ఈవెంట్లు ముందుగా ★ తో కనిపిస్తాయి, సాయంత్రం పుష్‌లో కూడా.')}</div>
  <form id="inf-wf" class="inf-wf"><input id="inf-wi" placeholder="${T('Add symbol','సింబల్ చేర్చు')}" autocapitalize="characters" autocomplete="off" maxlength="20"><button class="bk-c" type="submit">+ ${T('Add','చేర్చు')}</button></form>
  <div class="inf-chips" id="inf-wl">${wl.length?wl.map(s=>`<span class="inf-chip inf-wc">${esc(s)} <button data-wdel="${esc(s)}" aria-label="remove ${esc(s)}">×</button></span>`).join(''):`<span class="mut" style="font-size:12.5px">${T('Empty','ఖాళీ')}</span>`}</div><div id="inf-wmsg" class="bk-sub"></div></div>
  <div class="card"><b>${T('Upcoming for your list','నీ లిస్ట్ కోసం రానున్నవి')}</b>${up.length?up.map(u=>`<div class="bk-row inf-mv"><span><b>★ ${esc(u.x.symbol)}</b> <small class="mut">${esc(u.t)}</small></span><small class="mut">${infoDate(u.d)}</small></div>`).join(''):`<div class="mut" style="font-size:12.5px;margin-top:6px">${T('Nothing in the next 10 days.','వచ్చే 10 రోజుల్లో ఏమీ లేదు.')}</div>`}</div>`;
  b.insertAdjacentHTML('beforeend',infoWatchQuotes());
}
async function infoWlChange(list,msg){IFX.wl=list;wlSaveLocal(list);infoWatch();const ok=await infoWlPush(list);const m=document.getElementById('inf-wmsg');if(m)m.textContent=ok?'':T('Saved on this phone only (could not reach the server). The push highlight needs the server copy.','ఈ ఫోన్‌లో మాత్రమే సేవ్ అయింది (సర్వర్ అందలేదు). పుష్ హైలైట్ కోసం సర్వర్ కాపీ కావాలి.')}
/* ---------------- Learn ---------------- */
const lrGet=()=>{let s={done:{},best:{}};try{const r=localStorage.getItem(LRK);if(r)s=Object.assign(s,JSON.parse(r))}catch(e){}return s};
const lrSave=s=>{try{localStorage.setItem(LRK,JSON.stringify(s))}catch(e){}};
function infoLearn(){
  const b=document.getElementById('inf-body'),L=window.LEARN;if(!L){b.innerHTML='<div class="card mut">Learn content missing.</div>';return}
  const S=lrGet(),st=IFX.learn,M=L.M,lk=(m,i)=>m.id+':'+i,doneIn=m=>m.L.filter((_,i)=>S.done[lk(m,i)]).length;
  const total=M.reduce((n,m)=>n+m.L.length,0),done=Object.keys(S.done).filter(k=>S.done[k]).length;
  const nav=(v,m,l)=>{Object.assign(st,{v,m:m??st.m,l:l??st.l});if(v==='quiz'&&st.v!=='quiz')st.ans={};infoLearn();scrollTo(0,0)};
  const sub=`<div class="inf-lsub">${[['home',T('Modules','మాడ్యూల్స్')],['quiz',T('Quiz','క్విజ్')],['gloss',T('Glossary','పదకోశం')]].map(([k,l])=>`<button data-lv="${k}" aria-pressed="${(st.v===k)||(k==='home'&&(st.v==='mod'||st.v==='lesson'))}">${l}</button>`).join('')}</div>`;
  const d=new Date(Date.now()+5.5*36e5),tip=L.TIPS[(d.getUTCFullYear()*372+d.getUTCMonth()*31+d.getUTCDate())%L.TIPS.length];
  let h='';
  if(st.v==='home'){h=`<div class="inf-tip"><small>${T('Today\'s rule','ఈ రోజు rule')}</small><div>${tip}</div></div><div class="inf-prog"><div class="inf-bar"><i style="width:${total?done/total*100:0}%"></i></div><small class="mut">${done} / ${total} ${T('lessons','lessons')}</small></div>`+M.map((m,i)=>`<button class="card inf-mod" data-lm="${i}"><b>${m.t}</b><span class="mut">${m.d}</span><small class="mut">${doneIn(m)} / ${m.L.length} lessons${S.best[m.id]!=null?' · quiz '+S.best[m.id]+'/'+m.Q.length:''}</small><div class="inf-bar"><i style="width:${doneIn(m)/m.L.length*100}%"></i></div></button>`).join('')}
  else if(st.v==='mod'){const m=M[st.m];h=`<button class="inf-back" data-lv="home">← Modules</button><h3 style="margin:4px 0 8px">${m.t}</h3>`+m.L.map((l,i)=>`<button class="card inf-les" data-ll="${i}"><span class="inf-dot${S.done[lk(m,i)]?' on':''}">${S.done[lk(m,i)]?'✓':i+1}</span>${l.t}</button>`).join('')+`<button class="bk-c" data-lq="${st.m}" style="margin-top:10px">${m.t} quiz</button>`}
  else if(st.v==='lesson'){const m=M[st.m],l=m.L[st.l],k=lk(m,st.l);h=`<button class="inf-back" data-lm="${st.m}">← ${m.t}</button><div class="card inf-art"><h3>${l.t}</h3><ul>${l.b.map(x=>`<li>${x}</li>`).join('')}</ul>${l.ex?`<div class="inf-ex"><b>ఉదాహరణ: </b>${l.ex}</div>`:''}</div><div class="bk-seg"><button class="bk-c" data-lp ${st.l?'':'disabled'}>← ${T('Prev','ముందు')}</button><button class="bk-c" data-ld aria-pressed="${!!S.done[k]}">${S.done[k]?'Learned ✓':T('Mark learned','Learned గా మార్క్')}</button><button class="bk-c" data-ln>${st.l<m.L.length-1?T('Next','తర్వాత')+' →':'Quiz →'}</button></div>`}
  else if(st.v==='quiz'){const m=M[st.m],n=Object.keys(st.ans).length,c=Object.keys(st.ans).filter(i=>st.ans[i]===m.Q[i].a).length;
    h=`<div class="bk-seg">${M.map((x,i)=>`<button class="bk-c" data-lq="${i}" aria-pressed="${i===st.m}">${x.t}</button>`).join('')}</div>`+(n===m.Q.length?`<div class="inf-tip"><b>Score: ${c} / ${m.Q.length}</b> ${c===m.Q.length?'– అద్భుతం!':'– తప్పిన వాటి వివరణ చదవండి.'}</div>`:'')+m.Q.map((q,i)=>`<div class="card inf-q"><div><b>${i+1}. ${q.q}</b></div>${q.o.map((o,j)=>{let cl='inf-opt';if(st.ans[i]!=null){if(j===q.a)cl+=' ok';else if(j===st.ans[i])cl+=' no'}return `<button class="${cl}" data-qa="${i}:${j}"${st.ans[i]!=null?' disabled':''}>${o}</button>`}).join('')}${st.ans[i]!=null?`<div class="bk-sub">${q.e}</div>`:''}</div>`).join('')+`<button class="bk-c" data-lr>${T('Try again','మళ్ళీ ప్రయత్నించు')}</button>`}
  else{const f=(st.q||'').trim().toLowerCase();h=`<input type="search" id="inf-gs" class="inf-search" placeholder="${T('Search a term (e.g. Theta)','పదం వెతకండి (ఉదా: Theta)')}" value="${esc(st.q||'')}"><div id="inf-gl">${L.G.filter(g=>!f||(g[0]+' '+g[1]).toLowerCase().includes(f)).map(g=>`<div class="inf-g"><b>${g[0]}</b><div class="mut">${g[1]}</div></div>`).join('')||`<div class="mut">${T('Nothing found.','ఏమీ దొరకలేదు.')}</div>`}</div>`}
  b.innerHTML=sub+h+`<div class="mut inf-gen">${T('For learning only. Lot sizes, expiry days and charges change: check NSE / your broker. Progress is saved on this phone.','నేర్చుకోవడం కోసం మాత్రమే. Lot sizes, expiry days, charges మారుతుంటాయి: NSE / broker దగ్గర చూడండి. Progress ఈ ఫోన్‌లో save అవుతుంది.')}</div>`;
  const q=s=>b.querySelectorAll(s);
  q('[data-lv]').forEach(x=>x.onclick=()=>nav(x.dataset.lv==='quiz'?'quiz':x.dataset.lv));
  q('[data-lm]').forEach(x=>x.onclick=()=>nav('mod',+x.dataset.lm));
  q('[data-ll]').forEach(x=>x.onclick=()=>nav('lesson',st.m,+x.dataset.ll));
  q('[data-lq]').forEach(x=>x.onclick=()=>{st.ans={};nav('quiz',+x.dataset.lq)});
  q('[data-lr]').forEach(x=>x.onclick=()=>{st.ans={};infoLearn();scrollTo(0,0)});
  q('[data-lp]').forEach(x=>x.onclick=()=>st.l&&nav('lesson',st.m,st.l-1));
  q('[data-ld]').forEach(x=>x.onclick=()=>{const m=M[st.m],k=lk(m,st.l),S2=lrGet();S2.done[k]=!S2.done[k];lrSave(S2);infoLearn()});
  q('[data-ln]').forEach(x=>x.onclick=()=>{const m=M[st.m],k=lk(m,st.l),S2=lrGet();S2.done[k]=true;lrSave(S2);st.l<m.L.length-1?nav('lesson',st.m,st.l+1):(st.ans={},nav('quiz',st.m))});
  q('[data-qa]').forEach(x=>x.onclick=()=>{const [i,j]=x.dataset.qa.split(':').map(Number),m=M[st.m];st.ans[i]=j;if(Object.keys(st.ans).length===m.Q.length){const c=Object.keys(st.ans).filter(k=>st.ans[k]===m.Q[k].a).length,S2=lrGet();S2.best[m.id]=Math.max(S2.best[m.id]||0,c);lrSave(S2)}const y=scrollY;infoLearn();scrollTo(0,y)});
  const gs=document.getElementById('inf-gs');if(gs)gs.oninput=()=>{st.q=gs.value;const p=gs.selectionStart;infoLearn();const g2=document.getElementById('inf-gs');g2.focus();g2.setSelectionRange(p,p)};
}
/* ---------------- events (delegated) ---------------- */
document.addEventListener('click',e=>{
  const t=e.target;let x;
  if((x=t.closest('[data-inf]'))){IFX.seg=x.dataset.inf;infoView()}
  else if((x=t.closest('[data-more]'))){IFX.more[x.dataset.more]=true;infoEvents()}
  else if((x=t.closest('[data-wdel]'))){infoWlChange((IFX.wl||[]).filter(s=>s!==x.dataset.wdel))}
});
document.addEventListener('submit',e=>{if(e.target&&e.target.id==='inf-wf'){e.preventDefault();const i=document.getElementById('inf-wi'),s=(i.value||'').trim().toUpperCase();if(!/^[A-Z0-9][A-Z0-9&\-]{0,19}$/.test(s)){const m=document.getElementById('inf-wmsg');m.textContent=T('Enter an NSE symbol like TCS or M&M.','TCS లేదా M&M లాంటి NSE సింబల్ ఇవ్వండి.');return}const l=IFX.wl||[];if(l.length>=50)return;if(!l.includes(s))infoWlChange([...l,s]);else i.value=''}});
