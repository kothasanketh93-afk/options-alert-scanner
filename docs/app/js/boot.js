let started=false;function start(){if(started)return;started=true;lkIfOn();bannerSync();$('#gate').hidden=true;render().finally(()=>{fastBoot=false});pollAlerts();setInterval(()=>{if(mktLive()&&(!document.hidden||alertsOn))pollAlerts()},45000);setInterval(()=>{if(mktLive()&&tab=='today')lvPoll()},5000);setInterval(()=>{if(mktLive()&&(tab=='today'||tab=='vm')&&!document.hidden&&(window.__vmFresh=true)&&!document.querySelector('details[open]'))render()},60000)}
/* pull-to-refresh: candle-radar indicator. Pull down at the top; ring fills, release past the mark to reload this tab's data. */
(function(){let y0=null,dy=0,busy=false,el=null,TH=84;
  const C=2*Math.PI*15;
  const mk=()=>el||(el=Object.assign(document.createElement('div'),{id:'ptr',innerHTML:`<div class="pc"><svg viewBox="0 0 40 40" width="44" height="44"><circle class="trk" cx="20" cy="20" r="15"/><circle class="prg" cx="20" cy="20" r="15" stroke-dasharray="${C.toFixed(1)}" stroke-dashoffset="${C.toFixed(1)}"/><g class="cd"><line x1="20" y1="11" x2="20" y2="29"/><rect x="16.5" y="15" width="7" height="10" rx="1.6"/></g><path class="ok" d="M13 21l5 5 9-10"/></svg></div><div class="pt"></div>`}),document.body.appendChild(el),el);
  const set=(d,txt,state)=>{const e=mk(),p=Math.min(1,d/TH);e.style.transform=`translate(-50%,${Math.min(d*.55,64)-58}px)`;e.style.opacity=Math.min(1,d/30);e.dataset.s=state||(p>=1?'ready':'pull');e.querySelector('.prg').style.strokeDashoffset=(C*(1-p)).toFixed(1);e.querySelector('.pt').textContent=txt||''};
  const hide=()=>{const e=mk();e.classList.add('snap');e.style.transform='translate(-50%,-70px)';e.style.opacity=0;view.style.transform='';setTimeout(()=>{e.classList.remove('snap');e.dataset.s=''},260)};
  let was=false;
  document.addEventListener('touchstart',e=>{y0=(started&&!busy&&window.scrollY<=0&&e.touches.length===1&&!document.getElementById('sheet')&&!document.getElementById('tsheet'))?e.touches[0].clientY:null;dy=0;was=false},{passive:true});
  document.addEventListener('touchmove',e=>{if(y0===null)return;dy=e.touches[0].clientY-y0;const el=mk();if(dy<=4){set(0,'');return}el.classList.remove('snap');view.style.transition='none';view.style.transform=`translateY(${Math.min(dy*.3,40)}px)`;const ready=dy>=TH;set(dy,ready?T('Release to refresh','వదిలితే రిఫ్రెష్'):T('Pull to refresh','లాగి రిఫ్రెష్ చేయండి'));if(ready&&!was){was=true;try{navigator.vibrate&&navigator.vibrate(12)}catch(x){}}if(!ready)was=false},{passive:true});
  document.addEventListener('touchend',async()=>{if(y0===null)return;const go=dy>=TH;y0=null;const e=mk();view.style.transition='transform .25s';
    if(!go){hide();return}
    busy=true;e.classList.add('snap');e.style.opacity=1;e.style.transform='translate(-50%,10px)';view.style.transform='translateY(14px)';e.dataset.s='busy';e.querySelector('.pt').textContent=T('Refreshing…','రిఫ్రెష్ అవుతోంది…');
    const t0=Date.now();try{cache={};await render()}catch(x){}
    const wait=Math.max(0,700-(Date.now()-t0));await new Promise(r=>setTimeout(r,wait));
    const n=new Date(Date.now()+5.5*36e5).toISOString().slice(11,19);e.dataset.s='done';e.querySelector('.pt').textContent=T('Updated ','అప్‌డేట్ ')+n;try{navigator.vibrate&&navigator.vibrate(8)}catch(x){}
    setTimeout(()=>{busy=false;hide()},900)},{passive:true});
})();
$('#login').onsubmit=async e=>{e.preventDefault();$('#lerr').textContent='';try{const d=await derive($('#u').value,$('#p').value);if(d===HASH){try{localStorage.setItem('ok',HASH.slice(0,16))}catch(x){}start()}else $('#lerr').textContent='Wrong username or password'}catch(x){$('#lerr').textContent='Sign-in needs a secure (https) page'}};
let saved='';try{saved=localStorage.getItem('ok')||''}catch(e){}
if(/\.pages\.dev$/.test(location.hostname)||saved===HASH.slice(0,16))start();else $('#gate').hidden=false;   /* pages.dev sits behind Cloudflare Access (real login), so the old in-page gate is skipped there */

