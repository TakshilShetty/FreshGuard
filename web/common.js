const SB="__SUPABASE_URL__",KEY="__SUPABASE_ANON_KEY__",H={apikey:KEY,Authorization:"Bearer "+KEY};
const q=p=>fetch(SB+"/rest/v1/"+p,{headers:H}).then(r=>r.ok?r.json():Promise.reject(r.status));
const $=id=>document.getElementById(id);
const esc=v=>String(v??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const num=v=>v==null||v===""||isNaN(+v)?null:+v,f=(v,d=1)=>num(v)==null?"—":(+v).toFixed(d);

const FR={
 banana:{n:"Banana",t:[13,20],h:[85,95],max:6,accent:"#F4B400",blob:"#FFC531",soft:"#FFF5D2",tone:"amber",
  tag:"Ethanol & starch-to-sugar respiratory climber",focus:"MQ-3 #1 ethanol slope + peel colour",drop:2.5,
  sensors:[["Gas · MQ-3 #1","gas_raw","ADC","ethanol / ripening",4095]],colour:true},
 tomato:{n:"Tomato",t:[12.5,21],h:[80,90],max:7.5,accent:"#E5483F",blob:"#FF7D6B",soft:"#FFE4DF",tone:"crimson",
  tag:"CO2/VOC-heavy climacteric crop vulnerable to bruising",focus:"MQ-3 #2 VOC load + IMU impact monitoring",drop:2.1,
  sensors:[["Gas · MQ-3 #2","gas_mq3_b","ADC","ethanol / VOC",4095]]},
 egg:{n:"Egg",t:[4,15],h:[70,80],max:21,accent:"#D97706",blob:"#FDE68A",soft:"#FEF3C7",tone:"amber",
  tag:"Moisture & H2S/NH3 degradation egg crate",focus:"HX711 weight loss + MQ-135 H2S/NH3",drop:1.4,
  sensors:[["Weight · HX711","weight_g","g","moisture loss",null],["Gas · MQ-135","gas_mq135","ADC","H2S / NH3",4095]]}
};

const fk=v=>FR[String(v||"").toLowerCase()]?String(v).toLowerCase():"banana";
const lbl=r=>{const s=num(r?.risk_score);return s==null?"UNKNOWN":s<40?"FRESH":s<70?"RIPENING":"SPOILED"};
const tone=l=>l=="FRESH"?"lime":l=="RIPENING"?"amber":l=="SPOILED"?"crimson":"";
const barc=s=>s>70?"#FF5B57":s>40?"#FFC531":"#12B3A4";
const tag=(t,c="",d=false,p=false)=>`<span class="sw-tag ${c}">${d?`<span class="dot${p?" pulse":""}"></span>`:""}${esc(t)}</span>`;
const sized=(svg,w)=>svg.replace("<svg ",`<svg style="width:${w}px;height:${w}px;flex-shrink:0" `);

function fit(k,t,h){
 const p=FR[k];let ts,tt,hs,ht;
 if(t==null){ts="Unavailable";tt="amber"}else if(t>=p.t[0]&&t<=p.t[1]){ts=`Optimal (${p.t[0]}–${p.t[1]}°C)`;tt="lime"}else if(t>p.t[1]){ts=`+${(t-p.t[1]).toFixed(1)}°C Warm`;tt=t-p.t[1]>=6?"crimson":"amber"}else{ts=`-${(p.t[0]-t).toFixed(1)}°C Chilled`;tt="cyan"}
 if(h==null){hs="Unavailable";ht="amber"}else if(h>=p.h[0]&&h<=p.h[1]){hs=`Optimal (${p.h[0]}–${p.h[1]}%)`;ht="lime"}else if(h<p.h[0]){hs=`Dry (${h.toFixed(0)}%)`;ht="amber"}else{hs=`High Moisture (${h.toFixed(0)}%)`;ht="crimson"}
 return{ts,tt,hs,ht};
}

const ro=(a,v,u,n,d,fl,tn,offHint)=>{
 const val=num(v);
 return `<div class="sw-panel sw-readout ${tn}"><span class="sw-label">${esc(a)}</span><div class="val${val==null?" na":""}">${val==null?"— — —":val.toFixed(d)+(u?`<small>${esc(u)}</small>`:"")}</div><div class="bar"><i style="width:${fl==null||val==null?0:Math.max(0,Math.min(100,fl)).toFixed(0)}%"></i></div><div class="foot"><span class="note">${esc(val==null&&offHint?offHint:n)}</span>${val==null?tag("Sensor offline","amber"):tag("Measured","lime",true)}</div></div>`;
};

const connLabel=r=>{
 const c=String(r?.conn_type||"usb").toUpperCase(),b=num(r?.battery_pct);
 return b==null?c:`${c} · Battery ${b.toFixed(0)}%`;
};

function renderBg(onlyKey){
 const el=$("bg");if(!el)return;
 const pts=onlyKey
  ?[[onlyKey,6,10,70,.09,-14],[onlyKey,86,12,66,.1,18],[onlyKey,91,48,66,.08,-12],[onlyKey,4,54,60,.09,16],[onlyKey,88,82,64,.09,-18],[onlyKey,7,86,62,.08,22]]
  :[["banana",6,10,70,.09,-14],["egg",86,12,66,.1,18],["tomato",91,48,66,.08,-12],["egg",4,54,60,.09,16],["tomato",88,82,64,.09,-18],["banana",7,86,62,.08,22]];
 el.innerHTML=pts.map(([k,x,y,s,o,r])=>`<div class="fg-bg-item" style="--x:${x}%;--y:${y}%;--s:${s}px;--o:${o};--r:${r}deg">${ART[k]}</div>`).join("");
}

function renderHeader(activeKey){
 const el=$("header");if(!el)return;
 const links=[["home","/","Home"],["banana","/banana.html","Banana"],["tomato","/tomato.html","Tomato"],["egg","/egg.html","Egg"]];
 const back=activeKey!=="home"?`<a href="/" class="fg-back-link">← All produce</a>`:"";
 el.innerHTML=`<div class="sw-header">
  <div class="sw-brand"><span id="emblem">${sized(ART.harvest,54)}</span><div><div class="sw-wordmark">Fresh<span class="sw-mark">Guard</span></div>
   <div class="sw-descriptor">BANANA · TOMATO · EGG SPOILAGE &amp; TRANSIT INTELLIGENCE</div></div></div>
  <nav class="sw-nav" aria-label="Primary">${back}${links.map(([k,href,label])=>`<a href="${href}"${k===activeKey?' aria-current="page"':""}>${label}</a>`).join("")}</nav>
  <div class="sw-hstatus"><div class="sw-hcell"><span class="sw-label">Local time</span><div class="sw-hval" id="clock"></div></div>
   <div class="sw-hcell"><span class="sw-label">Data source</span><span id="srcTag"></span></div><div class="sw-demo-badge" id="badge">…</div></div>
 </div>`;
 const tickClock=()=>{const c=$("clock");if(c)c.textContent=new Date().toLocaleString()};
 tickClock();setInterval(tickClock,1000);
}

async function fetchLatest(){
 const all=await q("readings?select=*&order=id.desc&limit=60");
 if(!all||!all.length)return null;
 const nodeId=all[0].node_id||"BOX-1";
 const rows=all.filter(r=>(r.node_id||"BOX-1")===nodeId).reverse();
 const latest=rows[rows.length-1];
 const age=(Date.now()-new Date(latest.created_at))/1000;
 return{nodeId,rows,latest,age,live:age<120};
}

function updateStatus(data){
 const b=$("badge"),s=$("srcTag");
 if(!data){if(b)b.textContent="WAITING";if(s)s.innerHTML=tag("awaiting BOX-1","amber");return}
 if(b)b.textContent=data.live?"LIVE":"OFFLINE";
 if(s)s.innerHTML=data.live?tag("ESP32 live","lime"):tag("last data "+(data.age<3600?Math.round(data.age/60)+" min":Math.round(data.age/3600)+" h")+" ago","amber");
}

function renderSharedEnv(el,l,p){
 if(!el)return;
 const t=num(l.temperature_c),h=num(l.humidity_percent),sh=num(l.shock_g),pi=num(l.pitch_deg),roDeg=num(l.roll_deg);
 const tiltOk=pi!=null&&roDeg!=null&&Math.abs(pi)<10&&Math.abs(roDeg)<10;
 const tiltTag=sh==null?tag("Sensor offline","amber"):(pi==null||roDeg==null?tag("Measured","lime",true):tiltOk?tag("Level","lime"):tag(`Tilt ${Math.max(Math.abs(pi),Math.abs(roDeg)).toFixed(0)}°`,"amber"));
 const vibCard=`<div class="sw-panel sw-readout cyan"><span class="sw-label">Vibration · MPU6050</span><div class="val${sh==null?" na":""}">${sh==null?"— — —":sh.toFixed(2)+"<small>g</small>"}</div><div class="bar"><i style="width:${sh==null?0:Math.max(0,Math.min(100,sh/p.drop*100)).toFixed(0)}%"></i></div><div class="foot"><span class="note">drop limit ${p.drop}g</span>${tiltTag}</div></div>`;
 el.innerHTML=ro("Temperature",t,"°C",`target ${p.t[0]}–${p.t[1]}°C`,1,t==null?null:t/40*100,"coral")
  +ro("Humidity",h,"%",`target ${p.h[0]}–${p.h[1]}%`,0,h,"sky")
  +vibCard;
}

// Per-compartment AI result. Rows from before per-compartment scoring only carry the box fruit's scores.
const comp=(r,k)=>r?.compartments?.[k]||(fk(r?.fruit_type)===k&&r?.risk_score!=null?r:null);

function renderAssess(el,l,p,k,title){
 if(!el)return;
 const c=comp(l,k);
 if(!c){el.innerHTML=`<div class="sw-title"><span class="idx">AI</span>${esc(title)}</div><div class="sw-explain">AI assessment for the ${esc(p.n)} compartment is waiting for its first scored reading.</div>`;return}
 const L=lbl(c),sc=Math.max(0,Math.min(100,num(c.risk_score)||0));
 el.innerHTML=`<div class="sw-title"><span class="idx">AI</span>${esc(title)} <span class="tag">${tag("random forest","lime",true)}</span></div>
  <div class="sw-assess ${L.toLowerCase()}"><div class="big" style="font-size:1.85rem;display:flex;align-items:center;gap:.5rem">${sized(ART[k],28)}<span>${esc(L)} · ${esc(p.n)}</span></div><div class="sub">Risk Index: ${sc.toFixed(0)}% (${esc(String(c.risk_level||"—"))}) · Baseline @ 25°C: ${p.max} days</div></div>
  <div class="g g3" style="margin-top:1rem"><div><span class="sw-label">Risk score</span><div class="big">${sc.toFixed(0)}<small style="font-size:1.2rem">%</small></div><div class="hbar"><i style="width:${sc}%;background:${barc(sc)}"></i></div></div>
  <div><span class="sw-label">Shelf life left</span><div class="big">${f(c.shelf_life_days,1)} <small style="font-size:1.1rem">days</small></div></div>
  <div><span class="sw-label">Bio freshness</span><div class="hbar"><i style="width:${num(c.bio_freshness_score)||0}%;background:#12B3A4"></i></div><span class="sw-label">Handling integrity</span><div class="hbar"><i style="width:${num(c.handling_integrity_score)||0}%;background:#3AA0FF"></i></div><span class="sw-label">Composite transit</span><div class="hbar"><i style="width:${num(c.composite_transit_score)||0}%;background:#6B5BE6"></i></div></div></div>`;
}

// Home: one compact AI block per compartment.
function renderAssessAll(el,l){
 if(!el)return;
 el.innerHTML=`<div class="sw-title"><span class="idx">AI</span>Box AI summary · all compartments <span class="tag">${tag("random forest","lime",true)}</span></div>
  <div class="g g3">${Object.keys(FR).map(k=>{const p=FR[k],c=comp(l,k);
   if(!c)return `<div class="sw-assess"><div class="big" style="font-size:1.4rem;display:flex;align-items:center;gap:.5rem">${sized(ART[k],26)}<span>${esc(p.n)}</span></div><div class="sub">${tag("Awaiting AI score","amber")}</div></div>`;
   const L=lbl(c),sc=Math.max(0,Math.min(100,num(c.risk_score)||0));
   return `<div class="sw-assess ${L.toLowerCase()}"><div class="big" style="font-size:1.4rem;display:flex;align-items:center;gap:.5rem">${sized(ART[k],26)}<span>${esc(L)} · ${esc(p.n)}</span></div>
    <div class="sub">Risk ${sc.toFixed(0)}% (${esc(String(c.risk_level||"—"))}) · Shelf life ${f(c.shelf_life_days,1)} d</div><div class="hbar"><i style="width:${sc}%;background:${barc(sc)}"></i></div></div>`}).join("")}</div>`;
}

function poll(fn){
 const run=async()=>{try{await fn()}catch(e){const b=$("badge"),s=$("srcTag");if(b)b.textContent="OFFLINE";if(s)s.innerHTML=tag("error "+e,"crimson")}};
 run();return setInterval(run,3000);
}
