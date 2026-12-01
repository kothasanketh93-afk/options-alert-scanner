/* ---------- Azure VM tab: same Today screen (cards, icons, chips, names) fed with the VM's published trades (functions/azure/latest.js) ---------- */
async function vmData(){let j=null,err='';
  try{if(window.__vm&&Date.now()-window.__vm.t<15000&&!window.__vmFresh)j=window.__vm.j;else{window.__vmFresh=false;const r=await fetch('/azure/latest',{cache:'no-store'});if(r.ok){j=await r.json();window.__vm={t:Date.now(),j}}else{const e=await r.json().catch(()=>({}));err=e.error||('HTTP '+r.status)}}}catch(e){err=String(e.message||e)}
  return{j,err}}
/* VM json -> the same shape as the state file the Today screen reads (shadow trades only; nothing is a Telegram alert) */
function vmState(d,run,mcx){const s={last_run_at:run&&run.start||null};const key=mcx?'mcx_shadow_trades':null;
  (d&&d.trades||[]).forEach(t=>{const k=key||((t.src&&t.src!=='trades')?t.src:'shadow_trades');(s[k]??={})[t.trade_id]=(/^(WAITING|NOT_ENTERED|PENDING)/.test(String(t.status||'')))?t:{...t,actual_entry_time:t.actual_entry_time||t.alert_time,tracked_entry_price:t.tracked_entry_price??t.alert_premium}});return s}
async function vmView(){const{j,err}=await vmData();
if(!j){view.innerHTML=`<div class="card" style="padding:14px"><h3 style="margin:0 0 6px">${T('Azure VM','అజూర్ VM')}</h3><p class="mut" style="margin:0">${T('Nothing published yet','ఇంకా ఏమీ పబ్లిష్ కాలేదు')}: ${esc(err||'')}</p><p class="mut" style="font-size:12.5px;margin:8px 0 0">${T('The VM needs AZURE_PUBLISH_TOKEN in its .env, and the site needs the AZURE_READ_TOKEN secret.','VM లో AZURE_PUBLISH_TOKEN (.env), సైట్ లో AZURE_READ_TOKEN రహస్యం కావాలి.')}</p></div>`;return}
  return todayView(j)}
function vmAlertsHtml(j){const al=((j[effMkt()==='MCX'?'mcx':'nse']||{}).alerts)||[],hh=x=>x?String(x).slice(11,16):'';if(!al.length)return '';
  return `<details class="more" style="background:var(--panel);border:1px solid var(--line);border-radius:12px;margin-top:10px"><summary style="border:0">${T('VM alerts today','VM అలర్ట్లు ఈ రోజు')} (${al.length})</summary><div style="padding:0 12px 10px">${al.map(a=>`<div style="padding:6px 0;border-top:1px solid var(--line)"><small class="mut">${hh(a.t)}</small><div style="font-size:13px;white-space:pre-wrap;word-break:break-word">${esc(a.text)}</div></div>`).join('')}</div></details>`}
