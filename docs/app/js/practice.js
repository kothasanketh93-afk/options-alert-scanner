/* ---------- Practice tab: paper trading on live option quotes + discipline meter (engine: practice_engine.js, design: docs/PRACTICE_DESIGN.md) ----------
   Practice only. Trades live in this device's localStorage ('prac_v1'). Nothing here can place a real order. */
const PRK='prac_v1',PSYMS_NSE=['NIFTY','BANKNIFTY','SENSEX','MIDCPNIFTY'],PSYMS_MCX=['CRUDEOIL','NATURALGAS','GOLDM','GOLD','SILVERM'],pMcx=()=>ui.mkt==='MCX',pSyms=()=>pMcx()?PSYMS_MCX:PSYMS_NSE;
let PS={cfg:{},trades:[]},POPT=null,PIDX={},PBARS=null,pfErr='',pBusy=false,pTimer=null;
const PT={sym:'NIFTY',side:'CE',strike:'',lots:1,slPct:null,tgtPct:null,trail:null,msg:null};
let PSCAN=null,pScanAt=0;
function pracLoad(){let s=null;try{s=JSON.parse(localStorage.getItem(PRK))}catch(e){}
  PS=s&&Array.isArray(s.trades)?s:{cfg:{},trades:[]};PS.cfg=Object.assign({},PR.DEFAULT_CFG,PS.cfg||{});
  {const n0=PS.trades.length;   // one-off cleanup: MCX trades wrongly squared off at 15:31 by the NSE-only day-end guard (fixed 7 Dec)
   PS.trades=PS.trades.filter(t=>!(PR.isMcx(t.sym)&&t.status==='CLOSED'&&t.reason==='EOD'&&(t.tags||[]).includes('unverified')&&PR.minsOf(t.exitTs)<23*60+25));
   if(PS.trades.length!==n0)pracSave()}
  if(PT.trail==null)PT.trail=!!PS.cfg.trailOn;if(PT.slPct==null)PT.slPct=PS.cfg.slPct;if(PT.tgtPct==null)PT.tgtPct=PS.cfg.tgtPct}
function pracSave(){try{localStorage.setItem(PRK,JSON.stringify(PS))}catch(e){}}
pracLoad();
const pFeedAge=()=>{if(!POPT||!POPT.t)return null;const t=Date.parse(POPT.t);return isNaN(t)?null:Math.max(0,(Date.now()-t)/1000)};
const pOpen=()=>PS.trades.filter(t=>t.status==='OPEN');
const pq=k=>PIDX[k]||null;
const pm=v=>(v<0?'−':'')+'₹'+f0(Math.abs(v));
const pcl=v=>v>0?'pos':v<0?'neg':'mut';
const PTAG={ 'no-SL':['No SL','SL లేదు'],'big-risk':['Big risk','పెద్ద రిస్క్'],'revenge':['Revenge','రివెంజ్ ట్రేడ్'],'overtrade':['Over-trade','ఎక్కువ ట్రేడ్స్'],
  'after-limit':['After loss limit','నష్ట పరిమితి తర్వాత'],'late':['After stop time','ఆపే సమయం తర్వాత'],'rule-override':['Rule override','నియమం దాటావు'],
  'SL-ignored':['SL ignored','SL దాటి ఉంచావు'],'SL-removed':['SL removed','SL తీసేశావు'],'SL-widened':['SL widened','SL వెడల్పు చేశావు'],
  'expiry-day':['Expiry day','ఎక్స్‌పైరీ రోజు'],'with-scanner':['With scanner','స్కానర్‌తో కలిసి'],'against-scanner':['Against scanner','స్కానర్‌కు వ్యతిరేకం'],'mixed-scanner':['Scanner mixed','స్కానర్ మిశ్రమం'],'no-scanner-signal':['No scanner signal','స్కానర్ సిగ్నల్ లేదు'],'gap-through-SL':['Gapped through SL','SL దాటి గ్యాప్'],'closed-offline':['Closed while away','యాప్ మూసి ఉండగా క్లోజ్'],'unverified':['Unverified','నిర్ధారణ లేదు']};
const ptag=t=>{const x=PTAG[t]||[t,t];return `<span class="bk-pill ${/ignored|removed|widened|revenge|overtrade|after-limit|late|override|no-SL|big|against/.test(t)?'short':/^with-scanner$/.test(t)?'long':''}">${T(x[0],x[1])}</span>`};
const PRSN={closed:['Market is closed (09:15–15:30 Mon–Fri).','మార్కెట్ మూసి ఉంది (09:15–15:30).'],stale:['Live prices are stale or missing — no entry without a fresh price.','లైవ్ ధరలు పాతవి లేదా లేవు — తాజా ధర లేకుండా ఎంట్రీ లేదు.'],
  maxLots:['More lots than your limit.','పరిమితికి మించి లాట్లు.'],funds:['Not enough virtual funds for this order.','ఈ ఆర్డర్‌కు వర్చువల్ ఫండ్స్ సరిపోవు.'],maxTrades:['You reached today’s trade limit.','ఈ రోజు ట్రేడ్ పరిమితి దాటింది.'],maxLoss:['You reached today’s loss limit.','ఈ రోజు నష్ట పరిమితి దాటింది.'],
  stopTime:['Past your stop time.','ఆపే సమయం దాటింది.'],noSL:['No stop-loss set.','SL పెట్టలేదు.'],bigRisk:['Risk per trade is above your limit.','ట్రేడ్‌కు రిస్క్ పరిమితి కంటే ఎక్కువ.'],
  revenge:['Fast re-entry on the same index right after a loss (revenge pattern).','నష్టం వచ్చిన వెంటనే అదే ఇండెక్స్‌లో మళ్ళీ ఎంట్రీ (రివెంజ్ ట్రేడ్).']};

/* ---- data ---- */
async function pracFetch(){try{const r=await fetch(RAW+'options.json?t='+Date.now(),{cache:'no-store'});if(!r.ok)throw new Error('HTTP '+r.status);
    const j=await r.json();POPT=j;PIDX={};for(const s of Object.keys(j.u||{}))for(const st of Object.keys(j.u[s].s))for(const sd of ['CE','PE']){const q=j.u[s].s[st][sd];if(q)PIDX[q.k]=q}pfErr='';return true}
  catch(e){pfErr=String(e.message||e);return false}}
async function pracScan(){if(Date.now()-pScanAt<60000)return;pScanAt=Date.now();
  try{const r=await fetch(RAW+'state/'+PR.dayKey(Date.now())+'.json?t='+Date.now(),{cache:'no-store'});if(!r.ok)throw 0;const j=await r.json(),out=[];
    for(const k of Object.keys(j||{}))if(/trades$/.test(k)&&Array.isArray(j[k]))for(const t of j[k])if(t&&t.symbol&&t.direction&&t.alert_time)out.push({symbol:t.symbol,direction:t.direction,alert_time:t.alert_time});
    PSCAN=out}catch(e){PSCAN=null}}
async function pracBars(){try{const r=await fetch(RAW+'optbars.json?t='+Date.now(),{cache:'no-store'});if(!r.ok)return null;PBARS=await r.json();return PBARS}catch(e){return null}}
function pracToast(m){let t=document.getElementById('prtoast');if(!t){t=document.createElement('div');t.id='prtoast';t.className='prtoast';document.body.appendChild(t)}
  t.textContent=m;t.hidden=false;try{navigator.vibrate&&navigator.vibrate(120)}catch(e){}clearTimeout(t._h);t._h=setTimeout(()=>{t.hidden=true},6000)}
const pset=(el,h)=>{if(el&&el._h!==h){el.innerHTML=h;el._h=h}};
const pDesc=p=>`${p.sym} ${p.strike} ${p.side}`;
/* monitor every open position: replay bars for any time away, then check each live tick */
async function pracProcess(){
  const open=pOpen();if(!open.length)return;const now=Date.now(),age=pFeedAge();let changed=false;
  for(const p of open){
    const day=PR.dayKey(p.entryTs);
    const mx=PR.isMcx(p.sym),endM=mx?23*60+25:15*60+25;
    if(day!==PR.dayKey(now)||PR.minsOf(now)>=endM+6){          // a position carried past its trading day: squared off at the last price we saw
      const ts=p.entryTs-PR.minsOf(p.entryTs)*60000+endM*60000;PR.closeTrade(p,Math.max(0.05,p.lastBid*0.9975),Math.max(p.lastTs,ts),'EOD',['unverified']);changed=true;pracToast(T('Closed at day end: ','రోజు ముగింపులో క్లోజ్: ')+pDesc(p));continue}
    if(now-p.lastTs>90000){if(!PBARS||now-Date.parse(PBARS.t||0)>60000)await pracBars();
      const rb=PBARS?PR.replayBars(p,(PBARS.b||{})[p.key]||[],now):{closed:null,unverified:false};
      if(rb.closed){changed=true;pracToast(T('SL/Target hit while you were away: ','మీరు లేనప్పుడు SL/టార్గెట్ తాకింది: ')+pDesc(p)+' '+pm(rb.closed.net));continue}
      if(rb.unverified&&!p.tags.includes('unverified')){p.tags.push('unverified');changed=true}}
    const q=pq(p.key);if(!q||age==null||age>PS.cfg.staleSec*3)continue;
    const c=PR.onTick(p,q,now);changed=true;if(c)pracToast((c.reason==='TRAIL'?T('Trailing SL hit (profit locked): ','ట్రైలింగ్ SL తాకింది (లాభం లాక్): '):c.reason==='SL'?T('SL hit: ','SL తాకింది: '):c.reason==='TARGET'?T('Target hit: ','టార్గెట్ తాకింది: '):T('Closed: ','క్లోజ్: '))+pDesc(c)+' '+pm(c.net))}
  if(changed)pracSave()}
async function pracTick(){if(pBusy||document.hidden)return;const have=pOpen().length>0;if(tab!=='prac'&&!have)return;pBusy=true;
  try{await pracFetch();await pracProcess();if(tab==='prac'){await pracScan();pracPaint()}}finally{pBusy=false}}
function pracArm(){clearInterval(pTimer);pTimer=setInterval(pracTick,3000)}pracArm();
document.addEventListener('visibilitychange',()=>{if(!document.hidden)pracTick()});

/* ---- helpers for the ticket ---- */
const pChain=()=>(POPT&&POPT.u&&POPT.u[PT.sym])||null;
function pStrikes(){const c=pChain();if(!c)return[];return Object.keys(c.s).map(Number).sort((a,b)=>a-b)}
function pAtm(){const c=pChain();const ks=pStrikes();if(!c||!ks.length||c.spot==null)return ks[Math.floor(ks.length/2)];return ks.reduce((b,k)=>Math.abs(k-c.spot)<Math.abs(b-c.spot)?k:b,ks[0])}
function pCurQuote(){const c=pChain();if(!c)return null;const k=PT.strike||pAtm();const row=c.s[String(k)];return row&&row[PT.side]?{q:row[PT.side],strike:+k,c}:null}
const pLabel=(k,c)=>{const atm=pAtm(),st=c.step||50,d=(PT.side==='CE'?atm-k:k-atm)/st;return k===atm?'ATM':d>0?'ITM '+d:'OTM '+(-d)};
function pDraft(){const cq=pCurQuote();if(!cq)return null;const lots=Math.max(1,parseInt(PT.lots)||1),qty=lots*(cq.c.lot||1),f=PR.walkBook(cq.q,qty,'buy');if(!f)return null;
  const slp=parseFloat(PT.slPct),tp=parseFloat(PT.tgtPct);
  return{sym:PT.sym,side:PT.side,strike:cq.strike,exp:cq.c.exp,key:cq.q.k,lots,lot:cq.c.lot||1,qty,entry:f.price,ltp:cq.q.l,fill:f,
    trailPct:PT.trail?PS.cfg.trailPct:0,trailArm:PS.cfg.trailArm,sl:slp>0?PR.levels(f.price,slp,tp||0).sl:0,target:tp>0?PR.levels(f.price,slp||0,tp).target:0,q:cq.q}}

/* ---- paint ---- */
function pracPaintFeed(){const el=$('#pr-feed');if(!el)return;const a=pFeedAge(),n=pOpen().length;
  const ok=a!=null&&a<=PS.cfg.staleSec;
  let h=ok?`<span class="pos">● LIVE</span> <span class="mut">· ${a<5?T('now','ఇప్పుడు'):Math.round(a)+'s'} · ${T('real bid/ask depth','నిజమైన బిడ్/ఆస్క్ డెప్త్')}</span>`
    :`<span class="neg">● ${T('NO LIVE PRICES','లైవ్ ధరలు లేవు')}</span> <span class="mut">${a!=null?'· '+ageTxt(Math.round(a/60)):''} ${pfErr?'· '+pfErr:''}</span><div class="mut" style="font-size:12px;margin-top:4px">${T('The practice price feed runs on GitHub (Live price stream workflow) during market hours. Without it nothing can be entered, and open positions are not watched.','ప్రాక్టీస్ ధరల ఫీడ్ మార్కెట్ సమయంలో GitHub లో (Live price stream) నడవాలి. లేకపోతే ఎంట్రీ చేయలేవు, ఓపెన్ పొజిషన్లను గమనించలేము.')}</div>`;
  if(n&&!ok)h+=`<div class="neg" style="font-size:12px;margin-top:4px">${T('Open positions are NOT being watched right now.','ఓపెన్ పొజిషన్లు ఇప్పుడు గమనించబడటం లేదు.')}</div>`;pset(el,h)}
function pracPaintMeter(){const el=$('#pr-meter');if(!el)return;const c=PS.cfg,m=PR.meter(PS.trades,c,Date.now(),pMcx()),fd=PR.funds(PS.trades,c);
  const pill=(l,v,bad,warn)=>`<div class="pr-m ${bad?'bad':warn?'warn':'ok'}"><small>${l}</small><b>${v}</b></div>`;
  pset(el,`<div class="pr-meter">${pill(T('Trades','ట్రేడ్స్'),m.count+' / '+c.maxTrades,m.count>=c.maxTrades,m.count>=c.maxTrades-1)}${pill(T('Day loss','రోజు నష్టం'),pm(-m.loss)+' / '+pm(-c.maxLoss),m.loss>=c.maxLoss,m.loss>=c.maxLoss*.7)}${pill(T('Stop at','ఆపే సమయం'),pMcx()?(c.stopTimeMcx||'22:30'):c.stopTime,m.pastStop,false)}</div>
  <div class="mut" style="font-size:12.5px;margin:6px 2px 0">${T('Virtual account','వర్చువల్ ఖాతా')}: ${T('capital','క్యాపిటల్')} ${pm(fd.capital)} · ${T('available','అందుబాటులో')} <b>${pm(fd.available)}</b> · ${T('equity','ఈక్విటీ')} <b class="${pcl(fd.equity-fd.capital)}">${pm(fd.equity)}</b></div>
  <div class="${m.state==='stop'?'neg':m.state==='warn'?'warnc':'pos'}" style="font-size:12.5px;margin:4px 2px 0">${m.state==='stop'?T('STOP for today. New entries need an override and will be tagged.','ఈ రోజుకు ఆపు. కొత్త ఎంట్రీకి ఓవర్‌రైడ్ కావాలి, ట్యాగ్ అవుతుంది.'):m.state==='warn'?T('Close to a limit — be selective.','పరిమితికి దగ్గర — జాగ్రత్తగా ఎంచుకో.'):T('Within limits.','పరిమితుల్లో ఉంది.')}</div>`)}
function pracPaintTicket(){const el=$('#pr-q');if(!el)return;const c=pChain(),sel=$('#pr-strike');
  if(c&&sel){const ks=pStrikes(),cur=PT.strike||pAtm(),sig=ks.join(',')+PT.side;if(sel.dataset.sig!==sig){sel.innerHTML=ks.map(k=>`<option value="${k}">${k} · ${pLabel(k,c)}</option>`).join('');sel.dataset.sig=sig}
    if(document.activeElement!==sel)sel.value=String(PT.strike||cur);}
  const d=pDraft();
  if(!c){pset(el,`<div class="mut">${T('No option prices for this index yet.','ఈ ఇండెక్స్‌కు ఆప్షన్ ధరలు ఇంకా లేవు.')}</div>`);return}
  if(!d){pset(el,`<div class="mut">${T('Pick a strike.','స్ట్రైక్ ఎంచుకో.')}</div>`);return}
  const al=PR.alignment(PSCAN,d.sym,d.side,Date.now(),PS.cfg.scanMin),q=d.q,sp=q.a&&q.b?((q.a-q.b)/((q.a+q.b)/2)*100):null,risk=PR.riskOf(d.entry,d.sl,d.qty),exp=c.exp===PR.dayKey(Date.now());
  pset(el,`<div class="bk-trio"><div><small>Bid</small><b>${q.b??'—'}</b></div><div><small>LTP</small><b>${q.l}</b></div><div><small>Ask</small><b>${q.a??'—'}</b></div><div><small>${T('Spread','స్ప్రెడ్')}</small><b>${sp==null?'—':sp.toFixed(1)+'%'}</b></div></div>
  <div class="mut" style="font-size:12px;margin-top:6px">${T('Spot','స్పాట్')} ${c.spot!=null?f0(c.spot):'—'} · ${T('Expiry','ఎక్స్‌పైరీ')} ${c.exp}${exp?` <span class="neg">· ${T('EXPIRY DAY','ఎక్స్‌పైరీ రోజు')}</span>`:''} · ${T('Lot','లాట్')} ${c.lot} · OI ${q.oi!=null?f0(q.oi):'—'}</div>
  <div class="mut" style="font-size:12.5px;margin-top:6px">${T('Scanner (last','స్కానర్ (గత')} ${PS.cfg.scanMin} ${T('min)','నిమి)')}: ${al==null?T('not available','అందుబాటులో లేదు'):al==='with'?`<b class="pos">${T('same direction','అదే దిశ')}</b>`:al==='against'?`<b class="neg">${T('OPPOSITE direction','వ్యతిరేక దిశ')}</b>`:al==='mixed'?T('mixed signals','మిశ్రమ సిగ్నల్స్'):T('no signal on this index','ఈ ఇండెక్స్‌కు సిగ్నల్ లేదు')}</div>
  <div class="pr-fill"><div class="pr-l1">${T('Est. fill','అంచనా ఫిల్')} <b>₹${d.entry}</b> × ${d.qty}</div><div class="pr-note">${d.fill.noDepth?`<span class="neg">${T('no depth: assumed 1% spread','డెప్త్ లేదు: 1% స్ప్రెడ్ అనుకున్నాం')}</span>`:d.fill.beyond?`<span class="neg">${T('size beyond visible book','కనిపించే బుక్ దాటి సైజ్')}</span>`:'&nbsp;'}</div>
   <div class="pr-lv"><div><small>SL</small><b>${d.sl?'₹'+d.sl:'—'}</b></div><div><small>${T('Target','టార్గెట్')}</small><b>${d.target?'₹'+d.target:'—'}</b></div><div><small>${T('Risk','రిస్క్')} (${T('limit','పరిమితి')} ${pm(PS.cfg.maxRisk)})</small><b class="${risk>PS.cfg.maxRisk?'neg':''}">${risk==null?'—':pm(risk)}</b></div></div></div>`)}
function pracPosDyn(p){const q=pq(p.key),fx=q?PR.walkBook(q,p.qty,'sell'):null,ex=fx?fx.price:p.lastBid,gross=(ex-p.entry)*p.qty,net=gross-PR.charges(p.entry,ex,p.qty,p.sym).total,pc=(ex/p.entry-1)*100,w=Math.min(100,Math.abs(pc)*2);
  return `<div class="pr-row2"><span class="mut" style="font-size:12px">${T('If I exit now (after charges)','ఇప్పుడు ఎగ్జిట్ అయితే (ఛార్జీల తర్వాత)')}</span><b class="pr-net ${pcl(net)}">${pm(net)}</b></div>
  <div class="bk-bar"><i class="${net>=0?'g':'r'}" style="width:${w}%"></i></div>
  <div class="pr-px"><span>${T('Entry','ఎంట్రీ')} <b>${p.entry}</b></span><span>${T('Exit px','ఎగ్జిట్ ధర')} <b>${ex!=null?r2p(ex):'—'}</b></span><span class="${pcl(pc)}">${pc>=0?'+':''}${pc.toFixed(1)}%</span></div>`}
const pSig=p=>[p.id,p.sl,p.target,p.trailPct,p.tags.join(),p.slLog.length].join('|');
function pracPosCard(p){
  return `<div class="card pr-pos" data-pid="${p.id}"><div style="display:flex;justify-content:space-between;align-items:baseline"><b>${pDesc(p)}</b><span class="mut" style="font-size:12px">${p.qty} · ${p.exp.slice(5)}</span></div>
  <div class="pr-dyn">${pracPosDyn(p)}</div>
  <div class="bk-form"><div class="bk-g2" style="margin-top:4px"><div><label>SL ${p.sl?'':'<span class="neg">('+T('none','లేదు')+')</span>'}</label><input data-pr="sl" data-pid="${p.id}" inputmode="decimal" value="${p.sl??''}" placeholder="—"></div>
  <div><label>${T('Target','టార్గెట్')}</label><input data-pr="tg" data-pid="${p.id}" inputmode="decimal" value="${p.target??''}" placeholder="—"></div></div></div>
  <div style="display:flex;gap:6px;margin-top:8px;flex-wrap:wrap"><button class="pr-b" data-pr="setl" data-pid="${p.id}">${T('Set SL/Target','SL/టార్గెట్ సెట్')}</button><button class="pr-b" data-pr="trail" data-pid="${p.id}">${p.trailPct>0?T('Trail: ON','ట్రైల్: ఆన్'):T('Trail: off','ట్రైల్: ఆఫ్')}</button><button class="pr-b" data-pr="cost" data-pid="${p.id}">${T('SL → cost','SL → కాస్ట్')}</button><button class="pr-b" data-pr="nosl" data-pid="${p.id}">${T('Remove SL','SL తీసేయి')}</button><button class="pr-b exit" data-pr="exit" data-pid="${p.id}">${T('Exit now','ఇప్పుడే ఎగ్జిట్')}</button></div>
  ${p.trailPct>0?`<div class="mut" style="font-size:11.5px;margin-top:6px">${T('Trailing SL arms at','ట్రైలింగ్ SL మొదలు')} +${p.trailArm}% → ${p.trailPct}% ${T('below peak','శిఖరం కింద')}${p.slLog.some(x=>x.kind==='trail')?` · <b class="pos">${T('SL moved up to','SL పైకి వెళ్ళింది')} ₹${p.sl}</b>`:''}</div>`:''}
  <div class="bk-mt">${p.tags.map(ptag).join('')}</div></div>`}
const r2p=v=>Math.round(v*100)/100;
function pracPaintPos(){const el=$('#pr-pos');if(!el)return;const o=pOpen(),sig=o.map(pSig).join(';');
  if(el._sig!==sig){const ae=document.activeElement;if(ae&&ae.tagName==='INPUT'&&el.contains(ae))return;      // never rebuild while typing an SL
    el.innerHTML=o.length?`<h3 class="pr-h">${T('Open positions','ఓపెన్ పొజిషన్లు')} (${o.length})</h3>${o.map(pracPosCard).join('')}`:'';el._sig=sig;return}
  for(const p of o){const d=el.querySelector(`.pr-pos[data-pid="${p.id}"] .pr-dyn`);if(d){const h=pracPosDyn(p);if(d._h!==h){d.innerHTML=h;d._h=h}}}}   // live numbers only: inputs and buttons are never touched
function pracPaintToday(){const el=$('#pr-today'),sm=$('#pr-sum');if(!el||!sm)return;const day=PR.dayKey(Date.now());
  const cl=PS.trades.filter(t=>t.status==='CLOSED'&&PR.dayKey(t.entryTs)===day).sort((a,b)=>b.exitTs-a.exitTs);
  pset(el,cl.length?`<h3 class="pr-h">${T('Today','ఈ రోజు')}</h3>`+cl.map(t=>`<div class="card pr-row"><div style="display:flex;justify-content:space-between"><b>${pDesc(t)}</b><b class="${pcl(t.net)}">${pm(t.net)}</b></div>
   <div class="mut" style="font-size:12px">${t.entry} → ${t.exit} · ${t.retPct>=0?'+':''}${t.retPct}% · ${t.reason} · ${T('charges','ఛార్జీలు')} ${pm(t.charges)}</div><div class="bk-mt">${t.tags.map(ptag).join('')}</div></div>`).join(''):'');
  const s=PR.summary(PS.trades);
  pset(sm,s.n?`<h3 class="pr-h">${T('All practice trades','మొత్తం ప్రాక్టీస్ ట్రేడ్స్')} (${s.n})</h3><div class="card"><div class="bk-trio"><div><small>${T('Net','నికర')}</small><b class="${pcl(s.net)}">${pm(s.net)}</b></div><div><small>${T('Win %','గెలుపు %')}</small><b>${s.winRate}%</b></div><div><small>${T('Avg win','సగటు గెలుపు')}</small><b class="pos">${pm(s.avgWin)}</b></div><div><small>${T('Avg loss','సగటు నష్టం')}</small><b class="neg">${pm(s.avgLoss)}</b></div></div>
   <div class="mut" style="font-size:12.5px;margin-top:8px">${T('Charges paid','చెల్లించిన ఛార్జీలు')} ${pm(s.charges)} · ${T('gross','గ్రాస్')} ${pm(s.gross)}${s.rr!=null?` · ${T('win/loss size','గెలుపు/నష్టం పరిమాణం')} ${s.rr}×`:''}</div>
   ${s.cleanN<s.n?`<div style="font-size:13px;margin-top:8px">${T('Only rule-following trades','నియమాలు పాటించిన ట్రేడ్స్ మాత్రమే')} (${s.cleanN}): <b class="${pcl(s.cleanNet)}">${pm(s.cleanNet)}</b></div>`:''}
   ${s.ruleNet!==s.net?`<div style="font-size:13px;margin-top:4px">${T('If every SL had been respected','ప్రతి SL పాటించి ఉంటే')}: <b class="${pcl(s.ruleNet)}">${pm(s.ruleNet)}</b> <span class="mut">(${pm(s.ruleNet-s.net)})</span></div>`:''}
   ${Object.keys(s.byAlign).length?`<div style="font-size:13px;margin-top:8px"><b>${T('vs the scanner','స్కానర్‌తో పోలిక')}</b>: ${['with','against','mixed','none'].filter(k=>s.byAlign[k]).map(k=>`${({with:T('same dir','అదే దిశ'),against:T('opposite','వ్యతిరేకం'),mixed:T('mixed','మిశ్రమం'),none:T('no signal','సిగ్నల్ లేదు')})[k]} ${s.byAlign[k].n} · <span class="${pcl(s.byAlign[k].net)}">${pm(s.byAlign[k].net)}</span>`).join(' | ')}</div>`:''}
   <div class="bk-mt">${Object.keys(s.tagCount).map(k=>ptag(k)+`<span class="mut" style="font-size:11px">×${s.tagCount[k]}</span>`).join('')}</div></div>`:'')}
function pracPaintDays(){const el=$('#pr-days');if(!el)return;const d=PR.dailyStats(PS.trades).slice(0,10);if(!d.length){pset(el,'');return}
  const mx=Math.max(...d.map(x=>Math.abs(x.net)),1);
  pset(el,`<h3 class="pr-h">${T('Day by day','రోజు వారీ')}</h3><div class="card">${d.map(x=>`<div class="pr-day"><span class="mut" style="width:52px">${x.day.slice(5)}</span><span class="pr-dbar"><i class="${x.net>=0?'g':'r'}" style="width:${Math.max(3,Math.abs(x.net)/mx*100)}%"></i></span><b class="${pcl(x.net)}" style="width:74px;text-align:right">${pm(x.net)}</b><span class="mut" style="font-size:11px;width:78px;text-align:right">${x.wins}/${x.n}${x.tagged?' · ⚠'+x.tagged:''}</span></div>`).join('')}</div>`)}
function pracPaintMsg(){const el=$('#pr-msg');if(!el)return;const m=PT.msg;if(!m){el.innerHTML='';return}
  if(m.kind==='info'){el.innerHTML=`<div class="card ${m.bad?'pr-bad':''}" style="margin-top:8px">${m.text}</div>`;return}
  const items=[...m.pre.block.map(b=>[b,1]),...m.pre.warn.map(b=>[b,0])],hard=m.pre.block.some(b=>['closed','stale','maxLots','funds'].includes(b));
  el.innerHTML=`<div class="card pr-bad" style="margin-top:8px"><b>${hard?T('Cannot enter','ఎంట్రీ సాధ్యం కాదు'):T('Your own rules say wait','నీ నియమాలు ఆగమంటున్నాయి')}</b><ul style="margin:6px 0 8px 18px;padding:0">${items.map(i=>`<li>${T(PRSN[i[0]][0],PRSN[i[0]][1])}</li>`).join('')}</ul>
   ${hard?'':`<button class="pr-b exit" data-pr="override">${T('Enter anyway (will be tagged)','అయినా ఎంటర్ అవు (ట్యాగ్ అవుతుంది)')}</button> `}<button class="pr-b" data-pr="cancel">${T('Cancel','వద్దు')}</button></div>`}
function pracPaint(){pracPaintFeed();pracPaintMeter();pracPaintTicket();pracPaintPos();pracPaintToday();pracPaintDays();pracPaintMsg()}

/* ---- actions ---- */
function pracBuy(override){const d=pDraft(),now=Date.now();if(!d){PT.msg={kind:'info',bad:1,text:T('No price to trade.','ట్రేడ్ చేయడానికి ధర లేదు.')};pracPaintMsg();return}
  const pre=PR.preEntry(d,PS.trades,PS.cfg,now,pFeedAge());
  if(pre.block.some(b=>['closed','stale','maxLots','funds'].includes(b))||((pre.block.length||pre.warn.length)&&!override)){PT.msg={kind:'rules',pre};pracPaintMsg();return}
  const tags=PR.entryTags(pre,!!override,PR.alignment(PSCAN,d.sym,d.side,now,PS.cfg.scanMin));
  const p=PR.newPosition({id:now.toString(36)+Math.random().toString(36).slice(2,5),sym:d.sym,strike:d.strike,side:d.side,exp:d.exp,key:d.key,lots:d.lots,lot:d.lot,qty:d.qty,ts:now,entry:d.entry,ltp:d.ltp,sl:d.sl,target:d.target,tags,noDepth:d.fill.noDepth,beyond:d.fill.beyond,trailPct:d.trailPct,trailArm:d.trailArm});
  PS.trades.push(p);pracSave();PT.msg={kind:'info',text:`${T('Bought','కొన్నావు')} ${pDesc(p)} ${p.qty} @ ₹${p.entry}`};pracPaint()}
const pById=id=>PS.trades.find(t=>t.id===id);
function pracAct(a,id){const p=id?pById(id):null,now=Date.now();
  if(a==='override')return pracBuy(true);if(a==='cancel'){PT.msg=null;return pracPaintMsg()}
  if(!p||p.status!=='OPEN')return;
  if(a==='exit'){const q=pq(p.key);if(!q||(pFeedAge()||999)>PS.cfg.staleSec*3){PT.msg={kind:'info',bad:1,text:T('No fresh price — cannot exit now.','తాజా ధర లేదు — ఇప్పుడు ఎగ్జిట్ కాదు.')};return pracPaintMsg()}
    const c=PR.manualExit(p,q,now);pracSave();pracToast(T('Exited ','ఎగ్జిట్: ')+pDesc(c)+' '+pm(c.net));return pracPaint()}
  if(a==='trail'){PR.setTrail(p,p.trailPct>0?0:PS.cfg.trailPct,PS.cfg.trailArm);pracSave();return pracPaint()}
  if(a==='nosl'){PR.editSL(p,null,now);pracSave();return pracPaint()}
  if(a==='cost'){PR.editSL(p,p.entry,now);pracSave();return pracPaint()}
  if(a==='setl'){const el=document.querySelector(`[data-pr="sl"][data-pid="${id}"]`),tg=document.querySelector(`[data-pr="tg"][data-pid="${id}"]`);
    const sl=parseFloat(el&&el.value),t=parseFloat(tg&&tg.value);if(sl>0)PR.editSL(p,sl,now);else if(el&&el.value==='')PR.editSL(p,null,now);p.target=t>0?t:null;pracSave();pracPaint()}}
function pracCsv(){const H=['date','symbol','strike','side','expiry','lots','qty','entry','exit','reason','gross','charges','net','ret_pct','tags'];
  const rows=PS.trades.filter(t=>t.status==='CLOSED').map(t=>[PR.dayKey(t.entryTs),t.sym,t.strike,t.side,t.exp,t.lots,t.qty,t.entry,t.exit,t.reason,t.gross,t.charges,t.net,t.retPct,t.tags.join('|')]);
  const csv=[H,...rows].map(r=>r.map(v=>/[",\n]/.test(String(v))?'"'+String(v).replace(/"/g,'""')+'"':v).join(',')).join('\n'),a=document.createElement('a');
  a.href=URL.createObjectURL(new Blob([csv],{type:'text/csv'}));a.download='practice_trades.csv';document.body.appendChild(a);a.click();a.remove()}

/* ---- view ---- */
async function pracView(){pracLoad();if(!pSyms().includes(PT.sym)){PT.sym=pSyms()[0];PT.strike='';PT.msg=null}
  const c=PS.cfg;view.innerHTML=`<div class="card" style="padding:10px"><div style="display:flex;justify-content:space-between;align-items:center"><b>${T('Practice trading','ప్రాక్టీస్ ట్రేడింగ్')}</b><span class="bk-pill">${T('no real money','నిజమైన డబ్బు కాదు')}</span></div><div id="pr-feed" style="margin-top:6px"></div></div>
  <div id="pr-meter" style="margin-top:8px"></div>
  <div class="card pr-tk" style="margin-top:8px"><div class="pr-seg" id="pr-sym">${pSyms().map(s=>`<button data-pr="sym" data-v="${s}" aria-pressed="${PT.sym===s}">${s==='MIDCPNIFTY'?'MIDCAP':s==='BANKNIFTY'?'BANKNIFTY':s}</button>`).join('')}</div>
   <div class="pr-seg" style="margin-top:6px"><button data-pr="side" data-v="CE" aria-pressed="${PT.side==='CE'}" class="ce">CALL (CE)</button><button data-pr="side" data-v="PE" aria-pressed="${PT.side==='PE'}" class="pe">PUT (PE)</button></div>
   <div class="bk-form"><div class="bk-g2"><div><label>${T('Strike','స్ట్రైక్')}</label><select id="pr-strike" data-pr="strike"></select></div><div><label>${T('Lots','లాట్లు')}</label><input id="pr-lots" data-pr="lots" inputmode="numeric" value="${PT.lots}"></div></div>
   <div class="bk-g2"><div><label>SL % ${T('below entry','ఎంట్రీ కంటే కింద')}</label><input data-pr="slp" inputmode="decimal" value="${PT.slPct??''}" placeholder="—"></div><div><label>${T('Target % above','టార్గెట్ % పైన')}</label><input data-pr="tgp" inputmode="decimal" value="${PT.tgtPct??''}" placeholder="—"></div></div></div>
   <label class="pr-ck"><input type="checkbox" data-pr="trailck" ${PT.trail?'checked':''}> ${T('Trailing SL (arms at +'+c.trailArm+'%, trails '+c.trailPct+'% below peak)','ట్రైలింగ్ SL (+'+c.trailArm+'% వద్ద మొదలు, శిఖరం కింద '+c.trailPct+'%)')}</label>
   <div id="pr-q" style="margin-top:8px"></div><button class="pr-buy" data-pr="buy">${T('BUY (practice)','కొను (ప్రాక్టీస్)')}</button><div id="pr-msg"></div></div>
  <div id="pr-pos"></div><div id="pr-today"></div><div id="pr-sum"></div><div id="pr-days"></div>
  <details class="how" style="margin-top:10px"><summary>${T('My rules & data','నా నియమాలు & డేటా')}</summary><div class="bk-form"><div class="bk-g2"><div><label>${T('Max trades / day','రోజుకు గరిష్ట ట్రేడ్స్')}</label><input data-pr="cfg" data-k="maxTrades" inputmode="numeric" value="${c.maxTrades}"></div><div><label>${T('Max loss / day ₹','రోజుకు గరిష్ట నష్టం ₹')}</label><input data-pr="cfg" data-k="maxLoss" inputmode="numeric" value="${c.maxLoss}"></div></div>
   <div class="bk-g2"><div><label>${T('Virtual capital ₹','వర్చువల్ క్యాపిటల్ ₹')}</label><input data-pr="cfg" data-k="capital" inputmode="numeric" value="${c.capital}"></div><div><label>${T('Trail arms at +%','ట్రైల్ మొదలు +%')}</label><input data-pr="cfg" data-k="trailArm" inputmode="numeric" value="${c.trailArm}"></div></div>
   <div class="bk-g2"><div><label>${T('Trail % below peak','శిఖరం కింద ట్రైల్ %')}</label><input data-pr="cfg" data-k="trailPct" inputmode="numeric" value="${c.trailPct}"></div><div></div></div>
   <div class="bk-g2"><div><label>${T('Stop time (HH:MM)','ఆపే సమయం (HH:MM)')}</label><input data-pr="cfg" data-k="stopTime" value="${c.stopTime}"></div><div><label>${T('Max risk / trade ₹','ట్రేడ్‌కు గరిష్ట రిస్క్ ₹')}</label><input data-pr="cfg" data-k="maxRisk" inputmode="numeric" value="${c.maxRisk}"></div></div>
   <div style="display:flex;gap:8px;margin-top:10px"><button class="pr-b" data-pr="csv">${T('Export CSV','CSV ఎక్స్‌పోర్ట్')}</button><button class="pr-b exit" data-pr="reset">${T('Clear all practice data','మొత్తం ప్రాక్టీస్ డేటా తొలగించు')}</button></div>
   <div class="mut" style="font-size:12px;margin-top:8px">${T('Fills use the real bid/ask book (buy at ask, sell at bid) plus 0.25% slippage and full charges. SL is checked on every live tick and fills at the bid, so a gap loses more than the SL. Real trading is still a bit worse (nerves, queues). Stored on this device only.','ఫిల్స్ నిజమైన బిడ్/ఆస్క్ బుక్ వాడతాయి (ఆస్క్ వద్ద కొనుగోలు, బిడ్ వద్ద అమ్మకం) + 0.25% స్లిప్పేజ్ + పూర్తి ఛార్జీలు. SL ప్రతి లైవ్ టిక్‌లో చూడబడుతుంది, బిడ్ వద్ద ఫిల్ అవుతుంది, కాబట్టి గ్యాప్ SL కంటే ఎక్కువ నష్టం. నిజమైన ట్రేడింగ్ ఇంకా కొంచెం కష్టం. ఈ పరికరంలోనే సేవ్ అవుతుంది.')}</div></div></details>`;
  await pracFetch();pScanAt=0;await pracScan();if(pOpen().length)await pracProcess();if(!PT.strike&&pChain())PT.strike='';pracPaint()}
document.addEventListener('click',e=>{if(tab!=='prac')return;const b=e.target.closest('[data-pr]');if(!b||b.tagName==='INPUT'||b.tagName==='SELECT')return;const a=b.dataset.pr;
  if(a==='sym'){PT.sym=b.dataset.v;PT.strike='';PT.msg=null;document.querySelectorAll('#pr-sym button').forEach(x=>x.setAttribute('aria-pressed',x.dataset.v===PT.sym));pracPaint()}
  else if(a==='side'){PT.side=b.dataset.v;PT.msg=null;document.querySelectorAll('[data-pr="side"]').forEach(x=>x.setAttribute('aria-pressed',x.dataset.v===PT.side));pracPaint()}
  else if(a==='buy')pracBuy(false);else if(a==='csv')pracCsv();
  else if(a==='reset'){if(b.dataset.arm==='1'){PS.trades=[];pracSave();b.dataset.arm='';b.textContent=T('Cleared','తొలగించాం');pracPaint()}else{b.dataset.arm='1';b.textContent=T('Tap again to confirm','నిర్ధారణకు మళ్ళీ నొక్కు')}}
  else pracAct(a,b.dataset.pid)});
document.addEventListener('input',e=>{if(tab!=='prac')return;const t=e.target,a=t.dataset&&t.dataset.pr;if(!a)return;
  if(a==='lots'){PT.lots=t.value;pracPaintTicket()}else if(a==='slp'){PT.slPct=t.value;pracPaintTicket()}else if(a==='tgp'){PT.tgtPct=t.value;pracPaintTicket()}
  else if(a==='cfg'){const k=t.dataset.k;if(k==='stopTime'){if(/^\d{1,2}:\d{2}$/.test(t.value))PS.cfg.stopTime=t.value}else{const v=parseFloat(t.value);if(v>0)PS.cfg[k]=v}pracSave();pracPaintMeter()}});
document.addEventListener('change',e=>{if(tab!=='prac')return;const t=e.target;if(t.dataset&&t.dataset.pr==='trailck'){PT.trail=t.checked;return}if(t.dataset&&t.dataset.pr==='strike'){PT.strike=t.value;PT.msg=null;pracPaint()}});
