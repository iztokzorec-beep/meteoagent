'use strict';
const $=id=>document.getElementById(id);
let data=null,selected=null,chartData=[],plot=null;
const models=['ECMWF','GFS','ICON'];
const colors=['#098d86','#4469cb','#c77726','#8e579e'];
const fmt=(x,u='')=>x==null?'—':Number(x).toLocaleString('sl-SI',{maximumFractionDigits:1})+u;
const stamp=s=>s?new Date(s).toLocaleString('sl-SI',{timeZone:'Europe/Ljubljana',day:'numeric',month:'numeric',hour:'2-digit',minute:'2-digit'}):'—';
const day=s=>new Date(s+'T12:00:00Z').toLocaleDateString('sl-SI',{weekday:'short',day:'numeric',month:'numeric',timeZone:'Europe/Ljubljana'});
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
function cells(rows){return rows.map(r=>'<tr>'+r.map(v=>'<td>'+esc(v)+'</td>').join('')+'</tr>').join('')}
function selectedData(){return data.locations[selected]}
function render(){
 const d=selectedData(),o=d.observation,first=d.hourly[0],today=d.daily[0];
 $('places').querySelectorAll('button').forEach(b=>{b.classList.toggle('active',b.textContent===selected);b.setAttribute('aria-pressed',String(b.textContent===selected))});
 $('place').textContent=selected; $('subtitle').textContent=d.stale?'Zadnja shranjena napoved; osvežitev ni uspela.':'Napoved pridobljena '+stamp(d.generated);
 $('temperature').textContent=fmt(o&&!o.stale?o.temp:first?.temp,' °C');
 $('measurement').textContent=o&&!o.stale?'ARSO · '+o.station+' · '+stamp(o.time)+(o.distance>0?' · '+fmt(o.distance,' km od kraja'):''): 'Modelska temperatura; sveža meritev ni na voljo';
 $('metrics').innerHTML=[['Danes (preostanek)',fmt(today?.min)+' / '+fmt(today?.max,' °C')],['Padavine danes',fmt(today?.rain,' mm')],['Največji povpr. sunki',fmt(today?.gust,' km/h')],['Soglasje modelov',first?.agreement??'—']].map(([a,b])=>'<div class="metric"><span>'+esc(a)+'</span><strong>'+esc(b)+'</strong></div>').join('');
 const official=data.official.filter(a=>a.places.includes(selected));
 $('warnings').innerHTML=(data.cap_regions<5?'<p class="neutral">ARSO: nepopoln pregled ('+data.cap_regions+'/5 regij). Stanje ni zanesljivo.</p>':'')+official.map(a=>'<div class="alert '+(a.level>=3?'danger':'')+'"><small>ARSO · stopnja '+a.level+'/4 · '+esc(stamp(a.onset))+' – '+esc(stamp(a.expires))+'</small><strong>'+esc(a.title)+'</strong><p>'+esc(a.description)+'</p><details><summary>Navodila ARSO</summary><p>'+esc(a.instruction)+'</p></details></div>').join('')+d.alerts.map(a=>'<div class="alert"><small>Modeli · naslednjih 24 ur / sprememba</small>'+esc(a.title)+'</div>').join('')+(!official.length&&!d.alerts.length&&!d.stale&&data.cap_regions===5?'<p class="neutral">V pridobljenih podatkih ni opozoril za ta kraj. To ne zagotavlja varnih razmer.</p>':'')+(d.stale?'<p class="neutral">Modelska opozorila niso bila osvežena.</p>':'');
 $('daily').innerHTML=cells(d.daily.map(x=>[day(x.date)+(x.hours<23?' ('+x.hours+' h)':''),fmt(x.min)+' / '+fmt(x.max,' °C'),fmt(x.rain,' mm'),fmt(x.snow,' cm'),fmt(x.gust,' km/h'),fmt(x.spread,' °C'),Object.entries(x.models).map(([m,v])=>m+(v.hours<x.hours?' ('+v.hours+' h)':'')).join(', ')]));
 $('hourly').innerHTML=cells(d.hourly.slice(0,48).map(x=>[stamp(x.time),fmt(x.temp),...models.map(m=>fmt(x.models[m]?.temp)),fmt(x.rain,' mm'),fmt(x.snow,' cm'),fmt(x.gust,' km/h'),x.agreement+' ('+x.count+')']));
 $('scores').innerHTML=models.map(m=>{const s=d.score[m];return '<div class="score"><div><strong>'+m+'</strong><br><span class="neutral">'+s.n+' primerjav</span></div><div><b>'+fmt(s.mae,' °C')+'</b> MAE<br><span class="neutral">odklon '+fmt(s.bias,' °C')+'</span></div></div>'}).join('');
 $('scoreNote').textContent='MAE: manj je bolje. Pred sklepanjem počakaj na več primerjav. '+(o?'Postaja: '+o.station+' (razdalja '+fmt(o.distance,' km')+'); bližnja postaja ni nujno enaka kraju.':'Meritve trenutno niso na voljo.');
 $('history').replaceChildren(); d.history.forEach((v,i)=>{const opt=document.createElement('option');opt.value=i;opt.textContent=stamp(v.issued);$('history').append(opt)});historyRender();
 draw();
}
function historyRender(){const h=selectedData().history[Number($('history').value)];$('historic').innerHTML=h?cells(h.days.map(x=>[day(x.date),fmt(x.min)+' / '+fmt(x.max,' °C'),fmt(x.rain,' mm')])):'<tr><td colspan="3">Zgodovina se še zbira.</td></tr>'}
function draw(){
 if(!data||!selected)return;const d=selectedData();chartData=d.hourly.slice(0,Number($('range').value));const cv=$('chart'),rect=cv.getBoundingClientRect(),D=window.devicePixelRatio||1,W=rect.width,H=rect.height;
 cv.width=W*D;cv.height=H*D;const c=cv.getContext('2d');c.scale(D,D);const v=$('variable').value;
 const style=getComputedStyle(document.documentElement),ink=style.getPropertyValue('--muted'),grid=style.getPropertyValue('--border');
 const lines=[...models.map(m=>chartData.map(r=>r.models[m]?.[v]??null)),chartData.map(r=>r[v]??null)];
 const nums=lines.flat().filter(x=>x!=null);
 if(!nums.length){c.fillStyle=ink;c.fillText('Ni podatkov',20,30);plot=null;return}
 let min=Math.min(...nums),max=Math.max(...nums);if(v!=='temp')min=0;if(max===min)max=min+1;
 const pad={l:42,r:12,t:15,b:35};const x=i=>pad.l+(W-pad.l-pad.r)*i/Math.max(1,chartData.length-1),y=z=>pad.t+(H-pad.t-pad.b)*(max-z)/(max-min);plot={x,pad,W,n:chartData.length};
 c.font='11px system-ui';c.fillStyle=ink;c.strokeStyle=grid;c.lineWidth=1;
 for(let i=0;i<5;i++){const val=min+(max-min)*i/4;const yy=y(val);c.beginPath();c.moveTo(pad.l,yy);c.lineTo(W-pad.r,yy);c.stroke();c.fillText(fmt(val),2,yy+4)}
 const step=Math.max(1,Math.ceil(chartData.length/(W<500?4:8)));
 for(let i=0;i<chartData.length;i+=step){const st=stamp(chartData[i].time);c.fillText(st,x(i)-10,H-12)}
 lines.forEach((line,j)=>{c.strokeStyle=colors[j];c.lineWidth=j===3?2.8:1.6;c.setLineDash(j===3?[5,3]:[]);c.beginPath();let started=false;line.forEach((z,i)=>{if(z==null){started=false;return}if(started)c.lineTo(x(i),y(z));else{c.moveTo(x(i),y(z));started=true}});c.stroke()});c.setLineDash([]);
}
function inspect(e){if(!plot)return;const r=$('chart').getBoundingClientRect();const i=Math.max(0,Math.min(plot.n-1,Math.round((e.clientX-r.left-plot.pad.l)/(plot.W-plot.pad.l-plot.pad.r)*(plot.n-1))));const row=chartData[i],v=$('variable').value;if(row)$('point').textContent=stamp(row.time)+' · '+models.map(m=>m+' '+fmt(row.models[m]?.[v])).join(' · ')+' · Povp. '+fmt(row[v])}
async function load(){
 try{if(window.METEO_PREVIEW){data=window.METEO_PREVIEW;}else{const res=await fetch('data/latest.json',{cache:'no-store'});if(!res.ok)throw Error('HTTP '+res.status);data=await res.json();}selected=selected&&data.locations[selected]?selected:Object.keys(data.locations)[0];$('places').replaceChildren();Object.keys(data.locations).forEach(name=>{const b=document.createElement('button');b.textContent=name;b.onclick=()=>{selected=name;render()};$('places').append(b)});
 const age=(Date.now()-new Date(data.updated))/3600000;
 $('status').textContent='Zadnja osvežitev: '+stamp(data.updated)+' · Telegram '+(data.telegram_configured?'nastavljen':'ni nastavljen');
 $('error').textContent=(age>2?'Podatki so starejši od 2 ur. ':'')+(data.errors.length?'Nedosegljivi viri: '+data.errors.join(', '):'');
 $('arso').innerHTML=data.arso.length?data.arso.map(a=>'<div class="arso-row"><strong>'+esc(a.date)+'</strong><p>'+esc(a.description)+' · '+esc(fmt(a.min))+' / '+esc(fmt(a.max,' °C'))+'</p></div>').join(''):'<p class="neutral">Napoved ARSO trenutno ni na voljo.</p>';render();
 }catch(e){$('error').textContent='Podatkov ni mogoče prebrati. Za lokalni ogled zaženi start_local.bat ali python -m http.server 8000 --directory docs. '}
}
$('variable').onchange=draw;$('range').onchange=draw;$('history').onchange=historyRender;$('chart').addEventListener('pointermove',inspect);window.addEventListener('resize',draw);load();if(!window.METEO_PREVIEW)setInterval(load,300000);
