/* ---------- Broker tab: positions, orders and a guarded order ticket for connected brokers ---------- */
let brkSel='all',brkTimer=null,brkSt=null,brkOrd={};
/* Demo mode: fake data so the Broker tab can be tried without keys. Nothing is sent anywhere. Toggle in Settings > Brokers. */
const brkDemo=()=>{try{return localStorage.getItem('brkDemo')==='1'}catch(e){return false}};
const DEMO_ST={liveOrders:true,limits:{maxQty:130,maxOrders:5,lossRs:3000,devPct:15,allowMarket:false},brokers:[{id:'angelone',label:'Angel One SmartAPI',configured:true},{id:'mstock',label:'mStock (Type B)',configured:true}]};
const DEMO_BOOK=()=>({updated:new Date().toISOString(),brokers:[
 {broker:'angelone',errors:[],trades:[],positions:[{symbol:'NIFTY02DEC2625800CE',exchange:'NFO',product:'INTRADAY',qty:65,avg:118.5,ltp:140.2,pnl:1410.5},{symbol:'SENSEX04DEC2685000PE',exchange:'BFO',product:'INTRADAY',qty:20,avg:310,ltp:286.4,pnl:-472},{symbol:'BANKNIFTY30DEC2658000CE',exchange:'NFO',product:'INTRADAY',qty:0,avg:205,ltp:0,pnl:620}],
  orders:[{id:'D1001',time:'30-Nov-2026 09:47:12',symbol:'NIFTY02DEC2625800CE',exchange:'NFO',side:'BUY',qty:65,price:120,avg:118.5,type:'LIMIT',product:'INTRADAY',status:'COMPLETE',token:'45001'},
   {id:'D1002',time:'30-Nov-2026 10:22:40',symbol:'NIFTY02DEC2625900CE',exchange:'NFO',side:'BUY',qty:65,price:96,type:'LIMIT',product:'INTRADAY',status:'OPEN',token:'45002'},
   {id:'D1003',time:'30-Nov-2026 11:05:03',symbol:'SENSEX04DEC2685000PE',exchange:'BFO',side:'BUY',qty:20,price:310,avg:310,type:'LIMIT',product:'INTRADAY',status:'COMPLETE',token:'45003'},
   {id:'D1004',time:'30-Nov-2026 12:31:55',symbol:'MIDCPNIFTY30DEC2613000CE',exchange:'NFO',side:'BUY',qty:120,price:88,type:'LIMIT',product:'INTRADAY',status:'REJECTED',text:'Insufficient margin',token:'45004'}]},
 {broker:'mstock',errors:[],trades:[],positions:[{symbol:'NIFTY02DEC2625700PE',exchange:'NFO',product:'INTRADAY',qty:65,avg:72,ltp:64.5,pnl:-487.5}],
  orders:[{id:'M2001',time:'30-Nov-2026 13:10:21',symbol:'NIFTY02DEC2625700PE',exchange:'NFO',side:'BUY',qty:65,price:72,avg:72,type:'LIMIT',product:'INTRADAY',status:'COMPLETE',token:'46001'}]}]});
const bkParse=sym=>{const m=String(sym||'').match(/^([A-Z&]+?)(\d{2})([A-Z]{3})(\d{2})(\d+)(CE|PE)$/);return m?{u:m[1],exp:m[2]+' '+m[3][0]+m[3].slice(1).toLowerCase(),k:m[5],cp:m[6]}:{u:String(sym||'—'),exp:'',k:'',cp:''}};
const bkInr=v=>v==null?'—':'₹'+Math.abs(Math.round(v)).toLocaleString('en-IN');
const bkSgn=v=>v==null?'—':(v>=0?'+':'−')+bkInr(v);
let brkSeg='sig',brkSigs=[];
const DEMO_SIG=()=>[{sym:'NIFTY',strike:25850,dir:'CE',exp:'2026-12-01',prem:120.4,e:120.4,sl:92.34,t1:162.5,t2:190.56,strat:'orb_pivot',now:123.1,age:3,fresh:true,live:true,wait:true,lot:65},
 {sym:'BANKNIFTY',strike:58000,dir:'PE',exp:'2026-12-30',prem:410.2,e:410.2,sl:351,t1:480,t2:540,strat:'rfp',now:405.5,age:27,fresh:false,live:true,wait:false,lot:30}];
async function brkSignals(){
  if(brkDemo())return DEMO_SIG();
  const n=await loadState('').catch(()=>null);if(!n||!n.s||!n.s.trades)return[];
  return Object.values(n.s.trades).map(t=>{t._src='NSE';t._s=stat(t);t._lot=LOTS[t.symbol];t._est=est(t,t._lot);const m=adaptToday(t);m.age=ageMin(t.alert_time);m.wait=isWaitT(t._s,t);m.live=m.wait||isOpenT(t._s,t);m.lot=t._lot;m.fresh=m.live&&m.age!=null&&m.age<=20&&!!t.expiry;m.alertTime=t.alert_time;return m}).filter(m=>m.date===istDate(0)).sort((a,b)=>(b.live-a.live)||((a.age??1e9)-(b.age??1e9)))}
async function brkView(){
  let j=null,err='';
  if(brkDemo()){j=DEMO_BOOK();if(brkSel!=='all')j.brokers=j.brokers.filter(b=>b.broker===brkSel)}
  else try{const r=await fetch('/broker/book?broker='+encodeURIComponent(brkSel),{cache:'no-store'});if(r.ok)j=await r.json();else{const e=await r.json().catch(()=>({}));err=e.error||('HTTP '+r.status)}}catch(e){err=String(e.message||e)}
  const sts=brkDemo()?DEMO_ST:await fetch('/broker/status',{cache:'no-store'}).then(r=>r.json()).catch(()=>null),all=sts?sts.brokers:[];brkSt=sts;
  const sigsAll=await brkSignals().catch(()=>[]);brkSigs=sigsAll.filter(m=>m.live);
  const short=b=>b.label.split(' ')[0],lab=id=>(all.find(b=>b.id===id)||{label:id}).label.split(' ')[0];
  const hasBook=!!(j&&j.brokers&&j.brokers.length),B=hasBook?j.brokers:[];
  const pos=B.flatMap(b=>b.positions.map(p=>({...p,br:b.broker}))),ord=B.flatMap(b=>b.orders.map(o=>({...o,br:b.broker}))),errs=B.flatMap(b=>b.errors.map(e=>lab(b.broker)+' · '+e));
  brkOrd={};ord.forEach(o=>brkOrd[o.br+'|'+o.id]=o);
  const openP=pos.filter(p=>p.qty),shut=pos.filter(p=>!p.qty),tot=pos.reduce((a,p)=>a+(p.pnl||0),0),nOpen=ord.filter(o=>o.status==='OPEN').length;
  const up=pos.filter(p=>(p.pnl||0)>0).length,dn=pos.filter(p=>(p.pnl||0)<0).length,age=j&&j.updated?Math.max(0,Math.round((Date.now()-Date.parse(j.updated))/60000)):null;
  const hh=x=>{if(!x)return'';const m=String(x).match(/(\d{1,2}):(\d{2})/);return m?m[1].padStart(2,'0')+':'+m[2]:''};
  const multi=brkSel==='all'&&B.length>1;
  const head=(brkDemo()?`<div class="bk-demo">🧪 <span>${T('DEMO MODE · fake data, nothing is sent','డెమో మోడ్ · నకిలీ డేటా, ఏదీ పంపబడదు')}</span><button data-bkdemo="0">${T('Turn off','ఆఫ్')}</button></div>`:'')
   +`<div class="bk-seg"><button class="bk-c" data-bks="all" aria-pressed="${brkSel==='all'}">${T('All','అన్నీ')}</button>${all.map(b=>`<button class="bk-c" data-bks="${b.id}" aria-pressed="${brkSel===b.id}"><i class="bk-dot ${b.configured?'on':''}"></i>${esc(short(b))}</button>`).join('')}<button class="bk-c ghost" data-bkr="1" aria-label="${T('Refresh','రిఫ్రెష్')}">↻</button></div>`
   +(sts?(sts.liveOrders?`<div class="bk-lock on">🔓 <span>${T('Live orders ON','లైవ్ ఆర్డర్లు ఆన్')} · ${T('max qty','గరిష్ట పరిమాణం')} <b>${sts.limits.maxQty||'—'}</b> · ${T('max orders/day','రోజుకు ఆర్డర్లు')} <b>${sts.limits.maxOrders}</b></span></div>`:`<div class="bk-lock">🔒 <span>${T('Orders are locked · view only','ఆర్డర్లు లాక్ · చూడటం మాత్రమే')}</span></div>`):'')
   +`<div class="bk-segs">${[['sig',T('Signals','సిగ్నల్స్'),brkSigs.length],['pos',T('Positions','పొజిషన్లు'),openP.length],['ord',T('Orders','ఆర్డర్లు'),ord.length]].map(([k,l,n])=>`<button data-bkseg="${k}" aria-pressed="${brkSeg===k}">${l}<i>${n}</i></button>`).join('')}</div>`;
  const noBroker=()=>`<div class="bk-empty"><div class="bk-emoji">🔌</div><h3>${brkSel!=='all'&&all.length?T('This broker is not connected','ఈ బ్రోకర్ కనెక్ట్ కాలేదు'):T('No broker connected yet','ఏ బ్రోకరూ కనెక్ట్ కాలేదు')}</h3>
    <p>${err&&!/keys are not set/.test(err)?esc(err):T('Add the keys as Cloudflare Pages secrets yourself, then refresh. Tokens expire daily.','కీలను Cloudflare Pages secrets గా మీరే జోడించి, రిఫ్రెష్ చేయండి. టోకెన్లు రోజూ ముగుస్తాయి.')}</p>
    <div class="bk-keys"><div><b>Angel One</b><code>ANGEL_API_KEY</code><code>ANGEL_ACCESS_TOKEN</code></div><div><b>mStock</b><code>MSTOCK_API_KEY</code><code>MSTOCK_ACCESS_TOKEN</code></div></div>
    <button class="bk-cta" data-bkdemo="1">🧪 ${T('Try the demo','డెమో చూడండి')}</button></div>`;
  const posCard=p=>{const q=bkParse(p.symbol),pc=p.avg&&p.ltp?((p.qty<0?p.avg-p.ltp:p.ltp-p.avg)/p.avg*100):null,w=pc==null?0:Math.min(100,Math.abs(pc)*2);
    return`<div class="bk-pos ${p.qty?'':'shut'}"><div class="bk-top"><div><div class="bk-nm">${esc(q.u)} ${q.k?`<span class="bk-k">${esc(q.k)} ${esc(q.cp)}</span>`:''}</div>
    <div class="bk-mt">${q.exp?`<span class="bk-pill">${esc(q.exp)}</span>`:''}<span class="bk-pill ${p.qty>0?'long':p.qty<0?'short':''}">${p.qty>0?T('LONG','లాంగ్'):p.qty<0?T('SHORT','షార్ట్'):T('CLOSED','క్లోజ్')}${p.qty?' '+Math.abs(p.qty):''}</span>${p.product?`<span class="bk-pill">${esc(p.product)}</span>`:''}${multi?`<span class="bk-pill br">${esc(lab(p.br))}</span>`:''}</div></div>
    <div class="bk-pl ${cl(p.pnl)}">${bkSgn(p.pnl)}${pc!=null&&p.qty?`<small>${pc>=0?'+':'−'}${Math.abs(pc).toFixed(1)}%</small>`:''}</div></div>
    ${p.qty?`<div class="bk-bar"><i class="${pc>=0?'g':'r'}" style="width:${w}%"></i></div><div class="bk-px"><span>${T('Avg','సగటు')} <b>${p.avg??'—'}</b></span><span>→</span><span>LTP <b>${p.ltp??'—'}</b></span></div>`:''}</div>`};
  const ordCard=o=>{const q=bkParse(o.symbol),sc=o.status==='COMPLETE'?'ok':o.status==='OPEN'?'open':'bad';
    return`<div class="bk-ord ${sc}"><div class="bk-top"><div><div class="bk-nm">${esc(q.u)} ${q.k?`<span class="bk-k">${esc(q.k)} ${esc(q.cp)}</span>`:''}</div>
    <div class="bk-mt"><span class="bk-pill ${o.side==='BUY'?'long':'short'}">${esc(o.side)} ${o.qty??''}</span><span class="bk-pill">${esc(o.type||'')}${o.price?' @ '+o.price:''}</span>${o.avg?`<span class="bk-pill">${T('filled','ఫిల్')} ${o.avg}</span>`:''}${multi?`<span class="bk-pill br">${esc(lab(o.br))}</span>`:''}</div></div>
    <div class="bk-st ${sc}">${esc(o.status)}<small>${hh(o.time)}</small></div></div>${o.text&&o.status==='REJECTED'?`<div class="bk-why">⚠ ${esc(o.text)}</div>`:''}
    ${o.status==='OPEN'&&o.id?`<div class="bk-act"><button data-bkmod="${esc(o.br)}|${esc(o.id)}">${T('Modify price','ధర మార్చు')}</button><button class="danger" data-bkcan="${esc(o.br)}|${esc(o.id)}">${T('Cancel','రద్దు')}</button></div>`:''}</div>`};
  const sigCard=(m,i)=>{const lot=m.lot||LOTS[m.sym]||1,p=m.prem??m.e,cost=p&&lot?p*lot:null,risk=p!=null&&m.sl!=null?(p-m.sl)*lot:null,rew=p!=null&&m.t2!=null?(m.t2-p)*lot:null,rr=risk&&rew?rew/risk:null,fresh=m.fresh;
    return`<div class="bk-sig ${fresh?'fresh':'late'}"><div class="bk-top"><div><div class="bk-nm">${esc(m.sym)} <span class="bk-k">${esc(String(m.strike).replace(/\.0$/,''))} ${esc(m.dir)}</span></div><div class="bk-mt"><span class="bk-pill">${esc(nm(m.strat))}</span><span class="bk-pill">${esc(fmtD(m.exp))}</span><span class="bk-pill">${m.wait?T('waiting entry','ఎంట్రీ కోసం'):T('entered','ఎంట్రీ అయింది')}</span></div></div>
    <div class="bk-age ${fresh?'ok':''}"><i></i>${fresh?T('Fresh','తాజా'):T('Late','ఆలస్యం')}<small>${m.age!=null?ageTxt(m.age):''}</small></div></div>
    <div class="bk-lv"><div><small>${T('Entry','ఎంట్రీ')}</small><b>${p??'—'}</b></div><div><small>SL</small><b class="neg">${m.sl??'—'}</b></div><div><small>T1</small><b class="pos">${m.t1??'—'}</b></div><div><small>T2</small><b class="pos">${m.t2??'—'}</b></div></div>
    <div class="bk-rr">${risk!=null&&rew!=null?`${T('Risk','రిస్క్')} <b class="neg">${bkInr(risk)}</b> → ${T('reward','లాభం')} <b class="pos">${bkInr(rew)}</b>${rr?` · ${rr.toFixed(1)}×`:''}`:''}<span>${T('per lot','లాట్‌కు')}</span></div>
    <button class="bk-cta ${fresh?'':'dim'}" data-bksig="${i}" ${fresh?'':'disabled'}>${fresh?`⚡ ${T('BUY 1 lot','1 లాట్ కొను')} · ≈ ${cost?bkInr(cost):'—'}`:T('Entry window is over','ఎంట్రీ విండో ముగిసింది')}</button></div>`};
  let body='';
  if(brkSeg==='sig'){
    const last=sigsAll.find(m=>!m.live);
    body=`<div class="bk-h"><h3>${T('Live signals','లైవ్ సిగ్నల్స్')}</h3><span>${brkSigs.length}</span></div>`+(brkSigs.length?brkSigs.map(sigCard).join(''):`<div class="bk-empty" style="padding:20px 14px"><div class="bk-emoji">📡</div><h3>${T('No tradable signal right now','ఇప్పుడు ట్రేడ్ చేయదగిన సిగ్నల్ లేదు')}</h3><p>${T('New alerts from your main scanner appear here within a minute. Each is tradable for 20 minutes.','మీ ప్రధాన స్కానర్ అలర్ట్‌లు ఇక్కడ ఒక నిమిషంలో వస్తాయి. ప్రతిదీ 20 నిమిషాలు ట్రేడ్ చేయవచ్చు.')}</p>${last?`<p style="margin:0">${T('Last alert','చివరి అలర్ట్')}: <b>${esc(last.sym)} ${esc(String(last.strike).replace(/\.0$/,''))} ${esc(last.dir)}</b> ${esc(hhmm(last.alertTime))}</p>`:''}</div>`);
  }else if(!hasBook){body=noBroker()}
  else if(brkSeg==='pos'){
    body=`<div class="bk-hero"><div class="bk-lbl">${T('Day P&L','రోజు P&L')}${multi?' · '+T('all brokers','అన్ని బ్రోకర్లు'):''}</div><div class="bk-big ${cl(tot)}">${bkSgn(tot)}</div><div class="bk-trio"><div><small>${T('Open','ఓపెన్')}</small><b>${openP.length}</b></div><div><small>${T('Winning','లాభంలో')}</small><b class="pos">${up}</b></div><div><small>${T('Losing','నష్టంలో')}</small><b class="neg">${dn}</b></div><div><small>${T('Pending','పెండింగ్')}</small><b>${nOpen}</b></div></div></div>`
    +(errs.length?errs.map(e=>`<div class="bk-err">⚠ ${esc(e)}</div>`).join(''):'')
    +`<div class="bk-h"><h3>${T('Open positions','ఓపెన్ పొజిషన్లు')}</h3><span>${openP.length}</span></div>`+(openP.length?openP.map(posCard).join(''):`<div class="bk-none">${T('No open positions','ఓపెన్ పొజిషన్లు లేవు')}</div>`)
    +(shut.length?`<div class="bk-h"><h3>${T('Closed today','నేడు క్లోజ్')}</h3><span>${shut.length}</span></div>`+shut.map(posCard).join(''):'')}
  else{body=(errs.length?errs.map(e=>`<div class="bk-err">⚠ ${esc(e)}</div>`).join(''):'')+`<div class="bk-h"><h3>${T('Orders','ఆర్డర్లు')}</h3><span>${ord.length}</span></div>`+(ord.length?ord.map(ordCard).join(''):`<div class="bk-none">${T('No orders today','నేడు ఆర్డర్లు లేవు')}</div>`)}
  view.innerHTML=head+body+`<p class="bk-foot">${age!=null&&brkSeg!=='sig'?T('Updated '+age+' min ago','అప్‌డేట్ '+age+' నిమిషాల క్రితం')+' · ':''}${T('Every order is checked against your safety limits first.','ప్రతి ఆర్డర్ ముందు మీ భద్రతా పరిమితులతో తనిఖీ చేయబడుతుంది.')}</p>`;
  clearTimeout(brkTimer);brkTimer=setTimeout(()=>{if(tab==='brk'&&!$('#sheet'))render()},brkSeg==='sig'?20000:30000)}

async function bkPost(path,body){
  if(brkDemo()){await new Promise(r=>setTimeout(r,500));
    if(path==='preview')return{ok:true,j:{canSend:true,locked:false,blocked:[],warnings:[],sent:false}};
    if(path==='resolve')return{ok:true,j:{results:[{symbol:'NIFTY02DEC2626000CE',token:'45010',exchange:'NFO'},{symbol:'NIFTY02DEC2626000PE',token:'45011',exchange:'NFO'}]}};
    return{ok:true,j:{sent:true,orderId:'DEMO'+Math.floor(Math.random()*9000+1000)}}}
  const r=await fetch('/broker/'+path,{method:'POST',headers:{'content-type':'application/json','x-scanner-app':'1'},body:JSON.stringify(body)});let j={};try{j=await r.json()}catch(e){}return{ok:r.ok,j}}
let bkCanSend=false;
let bkM=null;
const bkMon=['JAN','FEB','MAR','APR','MAY','JUN','JUL','AUG','SEP','OCT','NOV','DEC'];
function bkContract(m,brokerId){const d=String(m.exp||'').split('-');if(d.length<3)return'';const k=String(m.strike).replace(/\.0$/,''),mi=+d[1]-1;
  return brokerId==='mstock'?`${m.sym}-${d[2]}${bkMon[mi][0]+bkMon[mi].slice(1).toLowerCase()}${d[0]}-${k}-${m.dir}`:`${m.sym}${d[2]}${bkMon[mi]}${d[0].slice(2)}${k}${m.dir}`}
async function bkTicket(m){
  if(!brkSt){brkSt=brkDemo()?DEMO_ST:await fetch('/broker/status',{cache:'no-store'}).then(r=>r.json()).catch(()=>null)}
  const sts=brkSt;if(!sts)return;bkM=m;const ready=sts.brokers.filter(b=>b.configured),first=(ready[0]||sts.brokers[0]),lot=LOTS[m.sym]||1,prem=m.prem??m.e;
  let sh=$('#sheet');if(sh)sh.remove();sh=document.createElement('div');sh.id='sheet';
  sh.innerHTML=`<div class="sh-bd" data-bkx="1"></div><div class="sh"><div class="sgrab" data-sdrag><i></i></div><div class="bk-form"><div class="bk-sh-h" data-sdrag><b>${T('Place order','ఆర్డర్ పెట్టు')}</b><button class="bk-x" data-bkx="1" aria-label="${T('Close','మూసివేయి')}">✕</button></div>
  <div class="bk-tk"><div class="bk-nm">${esc(m.sym)} <span class="bk-k">${esc(String(m.strike).replace(/\.0$/,''))} ${esc(m.dir)}</span></div><div class="bk-mt"><span class="bk-pill long">BUY</span><span class="bk-pill">${esc(m.exp||'')}</span><span class="bk-pill">${esc(nm(m.strat))}</span></div>
   <div class="bk-lv"><div><small>${T('Alert price','అలర్ట్ ధర')}</small><b>${prem??'—'}</b></div><div><small>${T('Stop-loss','స్టాప్‌లాస్')}</small><b class="neg">${m.sl??'—'}</b></div><div><small>T1</small><b class="pos">${m.t1??'—'}</b></div><div><small>T2</small><b class="pos">${m.t2??'—'}</b></div></div></div>
  ${ready.length?'':`<div class="bk-err">${T('Connect a broker first (add its secrets).','ముందుగా బ్రోకర్ కనెక్ట్ చేయండి (secrets పెట్టండి).')}</div>`}
  <input type="hidden" id="bf_d" value="BUY"><input type="hidden" id="bf_e" value="${['SENSEX','BANKEX'].includes(m.sym)?'BFO':'NFO'}"><input type="hidden" id="bf_o" value="LIMIT"><input type="hidden" id="bf_pr" value="INTRADAY"><input type="hidden" id="bf_g" value=""><input type="hidden" id="bf_f" value="${prem??''}"><input type="hidden" id="bf_s" value=""><input type="hidden" id="bf_t" value="">
  <label>${T('Broker','బ్రోకర్')}</label><select id="bf_b">${sts.brokers.map(b=>`<option value="${b.id}" ${b.configured?'':'disabled'} ${b.id===first.id?'selected':''}>${esc(b.label.replace(' SmartAPI','').replace(' (Type B)',''))}</option>`).join('')}</select>
  <label>${T('Lots','లాట్లు')} <span class="bk-hint">1 lot = ${lot}${sts.limits&&sts.limits.maxQty?' · max '+sts.limits.maxQty:''}</span></label><div class="bk-step"><button data-bklot="-1">−</button><input id="bf_l" type="number" min="1" inputmode="numeric" value="1"><button data-bklot="1">＋</button></div><input type="hidden" id="bf_q" value="${lot}">
  <label>${T('Limit price','లిమిట్ ధర')}${m.now!=null?` <span class="bk-hint">${T('last','చివరి')} ${m.now}</span>`:''}</label><input id="bf_p" type="number" min="0" step="0.05" inputmode="decimal" value="${prem??''}">
  <div class="bk-val" id="bf_v">—</div><div id="bf_c0" class="bk-res"></div><div id="bf_r" class="bk-res"></div>
  <button class="bk-cta alt" data-bkchk="1">${T('Check (sends nothing)','తనిఖీ (ఏదీ పంపదు)')}</button><div id="bf_c" class="bk-chk"></div>
  <label>${T('Type SEND to confirm','నిర్ధారించడానికి SEND టైప్ చేయండి')}</label><input id="bf_k" autocapitalize="characters" autocomplete="off" placeholder="SEND"><button class="bk-cta go" id="bf_go" data-bkgo="1" disabled>${T('Send BUY order','BUY ఆర్డర్ పంపు')}</button><div id="bf_x" class="bk-res"></div>
  <p class="bk-foot" style="margin:10px 0 0">${T('Only the entry is placed. Set your stop-loss and targets after it fills.','ఎంట్రీ మాత్రమే పెట్టబడుతుంది. ఫిల్ అయ్యాక స్టాప్‌లాస్, టార్గెట్లు మీరు పెట్టాలి.')}</p></div></div>`;
  document.body.appendChild(sh);bkCalc();bkAutoResolve()}
async function bkAutoResolve(){const b=$('#bf_b'),m=bkM;if(!b||!m)return;const id=b.value,c=bkContract(m,id),out=$('#bf_r');$('#bf_s').value=c;$('#bf_t').value='';bkCanSend=false;bkUpd();
  if(!c){out.className='bk-res bad';out.textContent=T('Expiry missing on this alert; cannot build the contract.','ఈ అలర్ట్‌లో ఎక్స్‌పైరీ లేదు; కాంట్రాక్ట్ తయారు కాలేదు.');return}
  if(id!=='angelone'){out.className='bk-res';out.innerHTML=`${esc(c)}<br><input id="bf_tm" placeholder="${T('paste instrument token','instrument token పేస్ట్ చేయండి')}" inputmode="numeric" style="margin-top:6px">`;return}
  out.className='bk-res';out.textContent=c+' · '+T('finding token…','టోకెన్ వెతుకుతోంది…');
  const r=await bkPost('resolve',{broker:id,exchange:$('#bf_e').value,text:c});
  if(!r.ok){out.className='bk-res bad';out.textContent=c+' · '+(r.j.error||'error');return}
  const rows=r.j.results||[],hit=rows.find(x=>x.symbol===c)||(brkDemo()?rows[0]:null);
  if(hit){$('#bf_s').value=hit.symbol;$('#bf_t').value=hit.token;out.className='bk-res ok';out.textContent='✓ '+hit.symbol}
  else{out.className='bk-res bad';out.textContent=c+' · '+T('no exact match at the broker','బ్రోకర్ దగ్గర ఖచ్చితమైన మ్యాచ్ లేదు')}}
const bkOrder=()=>({symbol:$('#bf_s').value,exchange:$('#bf_e').value,side:$('#bf_d').value,qty:$('#bf_q').value,orderType:$('#bf_o').value,product:$('#bf_pr').value,price:$('#bf_p').value,trigger:$('#bf_g').value||null,token:(($('#bf_tm')&&$('#bf_tm').value)||$('#bf_t').value).trim()});
function bkCalc(){const m=bkM;if(!m)return;const lot=LOTS[m.sym]||1,l=Math.max(1,parseInt($('#bf_l').value)||1),q=l*lot,p=+$('#bf_p').value||0;$('#bf_q').value=q;
  const v=$('#bf_v');if(v)v.innerHTML=T('Qty','పరిమాణం')+' <b>'+q+'</b> · '+T('Value','విలువ')+' <b>'+(p?'≈ '+bkInr(q*p):'—')+'</b>'+(m.sl&&p?' · '+T('Risk to SL','SL వరకు రిస్క్')+' <b class="neg">'+bkInr((p-m.sl)*q)+'</b>':'')}
const bkUpd=()=>{const g=$('#bf_go'),k=$('#bf_k');if(g&&k)g.disabled=!(bkCanSend&&k.value.trim().toUpperCase()==='SEND')};
document.addEventListener('click',e=>{const x=e.target.closest&&e.target.closest('[data-tradeti]');if(!x)return;e.preventDefault();e.stopPropagation();const t=(window._tt||[])[+x.dataset.tradeti];if(t){t._lot=t._lot||LOTS[t.symbol];bkTicket(adaptToday(t))}},true);
document.addEventListener('click',async e=>{
  const t=e.target;
  const dm=t.closest('[data-bkdemo]');if(dm){try{localStorage.setItem('brkDemo',dm.dataset.bkdemo)}catch(x){}if(dm.dataset.bkdemo==='1'){tab='brk';try{localStorage.setItem('v',tab)}catch(x){}}render();return}
  const sg=t.closest('[data-bkseg]');if(sg){brkSeg=sg.dataset.bkseg;render();return}
  const gs=t.closest('[data-bksig]');if(gs&&!gs.disabled){const m=brkSigs[+gs.dataset.bksig];if(m)bkTicket(m);return}
  const bs=t.closest('[data-bks]');if(bs){brkSel=bs.dataset.bks;render();return}
  if(t.closest('[data-bkr]')){render();return}
  if(t.closest('[data-bkx]')){const sh=$('#sheet');if(sh)sh.remove();return}
  const ls=t.closest('[data-bklot]');if(ls){const i=$('#bf_l');i.value=Math.max(1,(parseInt(i.value)||1)+(+ls.dataset.bklot));bkCanSend=false;bkUpd();bkCalc();return}
  if(t.closest('[data-bkchk]')){const out=$('#bf_c');out.className='bk-chk';out.textContent='…';$('#bf_go').disabled=true;
    const r=await bkPost('preview',{broker:$('#bf_b').value,order:bkOrder(),ref:$('#bf_f').value});
    if(!r.ok){out.innerHTML=`<div class="bad">✗ ${esc(r.j.error||'error')}</div>`;bkCanSend=false;bkUpd();return}const j=r.j;
    out.innerHTML=(j.locked?`<div class="bad">🔒 ${T('Orders are locked','ఆర్డర్లు లాక్ చేయబడ్డాయి')}</div>`:'')+j.blocked.map(x=>`<div class="bad">✗ ${esc(x)}</div>`).join('')+j.warnings.map(x=>`<div class="warnc">! ${esc(x)}</div>`).join('')+(j.canSend?`<div class="good">✓ ${T('All safety checks passed','అన్ని భద్రతా తనిఖీలు పాస్')}</div>`:'');
    bkCanSend=!!j.canSend;bkUpd();return}
  if(t.closest('[data-bkgo]')){const out=$('#bf_x');out.className='bk-res';out.textContent='…';$('#bf_go').disabled=true;const r=await bkPost('place',{broker:$('#bf_b').value,order:bkOrder(),ref:$('#bf_f').value,confirm:true});
    out.className='bk-res '+(r.ok?'ok':'bad');out.textContent=r.ok?'✓ '+T('Sent. Order id','పంపబడింది. ఆర్డర్ id')+' '+(r.j.orderId||'—'):(r.j.error||'error')+(r.j.reasons?'\n'+r.j.reasons.join('\n'):'')+(r.j.message?'\n'+r.j.message:'');bkCanSend=false;if(r.ok)setTimeout(()=>{const sh=$('#sheet');if(sh)sh.remove();render()},1400);return}
  const cn=t.closest('[data-bkcan]');if(cn){const[b,id]=cn.dataset.bkcan.split('|'),o=brkOrd[b+'|'+id]||{};if(!confirm(T('Cancel this order?\n','ఈ ఆర్డర్‌ను రద్దు చేయాలా?\n')+(o.symbol||'')+' '+(o.side||'')+' '+(o.qty||'')))return;
    const r=await bkPost('cancel',{broker:b,orderId:id,confirm:true});alert(r.ok?T('Cancel sent','రద్దు పంపబడింది'):(r.j.error||'error')+(r.j.message?'\n'+r.j.message:''));render();return}
  const md=t.closest('[data-bkmod]');if(md){const[b,id]=md.dataset.bkmod.split('|'),o=brkOrd[b+'|'+id];if(!o)return;const np=prompt(T('New limit price for ','కొత్త లిమిట్ ధర: ')+(o.symbol||''),o.price||'');if(np==null||!(+np>0))return;
    const r=await bkPost('modify',{broker:b,orderId:id,order:{symbol:o.symbol,exchange:o.exchange||'NFO',side:o.side,qty:o.qty,orderType:/SL|STOP/i.test(o.type||'')?'STOP_LOSS':'LIMIT',product:/INTRA|MIS|^I$/i.test(o.product||'')?'INTRADAY':'CARRYFORWARD',price:np,token:o.token||''},confirm:true});
    alert(r.ok?T('Modify sent','మార్పు పంపబడింది'):(r.j.error||'error')+(r.j.reasons?'\n'+r.j.reasons.join('\n'):'')+(r.j.message?'\n'+r.j.message:''));render();return}});
document.addEventListener('change',e=>{if(e.target.id==='bf_b')bkAutoResolve()});
document.addEventListener('input',e=>{const id=e.target.id;if(id==='bf_k')bkUpd();else if(e.target.closest&&e.target.closest('.bk-form')){bkCanSend=false;bkUpd();if(['bf_l','bf_p'].includes(id))bkCalc()}});
