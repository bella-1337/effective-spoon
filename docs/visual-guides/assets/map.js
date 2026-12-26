// Draws and plays the inference map from map-services.js, map-paths.js, and map-notes.js.
const $=s=>document.querySelector(s),esc=s=>String(s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const src=r=>r?(r.startsWith('svc:')?SERVICES[r.slice(4)].file:r.split('|')[0]):'';
const S={...DEFAULTS,profiles:new Set()};let P=PATHS[0],T,H=0,timer=null,view='paths';
const W=152,HT=40,CX=172,RY=53,X=id=>12+NODES[id][0]*CX,Y=id=>18+NODES[id][1]*RY,HH=id=>HT+((NODES[id][3]||1)-1)*RY;
const COL={req:'var(--orange)',ret:'var(--teal)',bg:'var(--cobalt)',local:'var(--orange)',stop:'var(--ember)'};
function needs(){for(const x of P.need(effective(P,S)))S.profiles.add(x)}
function pick(id){P=pathById(id)||PATHS[0];H=0;stop();needs();render()}
function points(a,b){const ca=NODES[a][0],cb=NODES[b][0],n=[...(a+b)].reduce((t,c)=>(t*31+c.charCodeAt())%997,7)%7*2-6,dir=cb<ca?-1:1;
 const port=(id,o)=>{const t=Y(id),h=HH(id);return h>HT?Math.max(t+14,Math.min(t+h-14,Y(o)+HH(o)/2)):t+h/2+n/2};const ya=port(a,b),yb=port(b,a),xa=dir>0?X(a)+W:X(a),xb=ca===cb?X(b)+W:dir>0?X(b):X(b)+W;
 const va=xa+dir*10+n*.8,vb=ca===cb?va:xb-dir*10+n*.8;if(Math.abs(ca-cb)<=1)return[[xa,ya],[va,ya],[va,yb],[xb,yb]];
 const obs=Object.keys(NODES).filter(k=>NODES[k][0]>Math.min(ca,cb)&&NODES[k][0]<Math.max(ca,cb)).map(k=>[Y(k)-8,Y(k)+HH(k)+2]);let best=null,cost=1e9;
 for(let y=4;y<708;y++){if(obs.some(o=>y>o[0]&&y<o[1]))continue;const c=Math.abs(y-ya)+Math.abs(y-yb);if(c<cost){cost=c;best=y}}
 return[[xa,ya],[va,ya],[va,best],[vb,best],[vb,yb],[xb,yb]]}
function wire(a,b){return a===b?'':'M'+points(a,b).map(p=>p.join(' ')).join('L')}
function head(a,b,c){const p=points(a,b),[x,y]=p.at(-1),d=Math.sign(x-p.at(-2)[0])||1;return`<path fill="${c}" d="M${x} ${y}l${-d*9} -5v10z" pointer-events="none"/>`}
function tag(id){if(SERVICES[id])return SERVICES[id].profiles.join(' · ');return GPU.includes(id)?'gpu-host':''}
function drawMap(){const E=T.S,used=new Set(T.hops.flatMap(h=>[h.a,h.b])),h=T.hops[H];
 let o='<rect x="0" y="548" width="1200" height="162" fill="var(--bg)"/><text x="12" y="566" font-size="12" fill="var(--mute)">Start-up jobs and upkeep</text>';
 const seen=new Set();for(const q of T.hops){const k=[q.a,q.b].sort().join();if(q.a!==q.b&&!seen.has(k)){seen.add(k);o+=`<path class="e" d="${wire(q.a,q.b)}"/>`}}
 if(h&&h.a!==h.b)0;
 for(const id in NODES){const x=X(id),y=Y(id),hh=HH(id),on=isOn(id,{...E,profiles:S.profiles}),n=LABEL2[id]||label(id),lines=Array.isArray(n)?n:[n],act=h&&(h.a===id||h.b===id);
  const out=!SERVICES[id],fs=Math.min(12,(W-14)/(Math.max(...lines.map(l=>l.length))*.61)),cy=y+hh/2,tg=[tag(id),on?'':'off'].filter(Boolean).join(' · '),tw=tg.length*5.5+8;
  o+=`<g class="node ${on?'':'off'} ${used.has(id)?'':'dim'} ${act?'act':''}" style="--c:${h?COL[h.kind]:''}" data-id="${id}" tabindex="0" role="button" aria-label="${esc(label(id)+(tag(id)?', profile '+tag(id):'')+(on?'':', not running'))}"><rect class="b" x="${x}" y="${y}" width="${W}" height="${hh}" rx="${out?14:5}"/>`;
  if(lines.length>1)o+=lines.map((l,i)=>`<text class="nm" x="${x+8}" y="${cy-3+i*13}" font-size="${fs.toFixed(1)}" font-family="var(--mono)">${l}</text>`).join('');
  else o+=`<text class="nm" x="${x+8}" y="${cy-2}" font-size="${fs.toFixed(1)}" ${out?'font-weight="600"':'font-family="var(--mono)"'}>${esc(lines[0])}</text><text class="role" x="${x+8}" y="${cy+12}" font-size="10.5">${esc(NODES[id][2])}</text>`;
  if(tg)o+=`<rect class="tag" x="${x+W-tw-5}" y="${y-7}" width="${tw}" height="13" rx="3"/><text class="tt" x="${x+W-tw-1}" y="${y+3}" font-size="9" font-family="var(--mono)">${tg}</text>`;
  o+='</g>'}
 if(h&&h.a!==h.b){const d=wire(h.a,h.b),c=COL[h.kind];o+=`<path class="cur" stroke="${c}" d="${d}" pointer-events="none"/>`+head(h.a,h.b,c)+(matchMedia('(prefers-reduced-motion:reduce)').matches?'':`<circle r="5" fill="${c}" pointer-events="none"><animateMotion dur="1.3s" repeatCount="indefinite" path="${d}"/></circle>`)}
 const m=$('#map');m.innerHTML=`<svg viewBox="0 0 1200 712">${o}</svg>`;
 if(h){if(innerWidth<=760){const span=Math.abs(X(h.a)-X(h.b))+W+40;m.firstChild.style.width=Math.max(560,Math.min(1000,m.clientWidth*1200/span))+'px'}const k=m.firstChild.getBoundingClientRect().width/1200,f=(lo,hi,p,s)=>lo<p||hi>p+s?Math.max(0,(lo+hi)/2-s/2):p;const ys=[Y(h.a),Y(h.b)],xs=[X(h.a),X(h.b)];m.scrollTo(f((Math.min(...xs)-10)*k,(Math.max(...xs)+W+10)*k,m.scrollLeft,m.clientWidth),f((Math.min(...ys)-10)*k,(Math.max(...ys)+60)*k,m.scrollTop,m.clientHeight))}}
function visible(c){const x=CONTROLS[c];return P.c.includes(c)&&(!x[2]||x[2](effective(P,S)))}
function drawTop(){$('#top').innerHTML=`<select id="pk" aria-label="Path">${PATHS.map(p=>`<option value="${p.id}" ${p===P?'selected':''}>${esc(p.n)}</option>`).join('')}</select><h2 data-s>${esc(P.n)}</h2><p>${split(P.s).map(x=>`<span data-s>${esc(x)}</span>`).join(' ')}</p><div id="ctl">${P.c.filter(visible).map(c=>`<label>${CONTROLS[c][0]}<select data-c="${c}">${CONTROLS[c][1].map(([v,l],i)=>`<option value="${i}" ${S[c]===v?'selected':''}>${l}</option>`).join('')}</select></label>`).join('')}</div>`}
function drawHop(){const h=T.hops[H];$('#hop').innerHTML=h?`<span class="r">${H+1} of ${T.hops.length} · ${h.a===h.b?esc(label(h.a)):esc(label(h.a))+' → '+esc(label(h.b))}</span><br><b data-s>${esc(h.title)}</b><p>${split(h.detail).map(x=>`<span data-s>${esc(x)}</span>`).join(' ')}</p><span class="src">${esc(src(h.ref))}</span>`:'';
 $('#strip').innerHTML=T.hops.map((q,i)=>`<button class="${q.kind}" data-h="${i}" aria-pressed="${i===H}" title="${esc(q.title)}" aria-label="Step ${i+1}: ${esc(q.title)}">${i+1}</button>`).join('');const b=$('#strip [aria-pressed=true]');if(b){const s=$('#strip');s.scrollLeft=b.offsetLeft-s.offsetLeft-s.clientWidth/2}
 $('#prev').disabled=H===0;$('#next').disabled=H>=T.hops.length-1}
function cmd(){return './scripts/maintenance.py up '+PROFILES.map(p=>p[0]).filter(p=>S.profiles.has(p)).map(p=>'--profile '+p).join(' ')+' -d --wait'}
function drawChrome(){$('#prof').innerHTML='<span>Profiles to run</span>'+PROFILES.map(([p,d])=>`<button data-p="${p}" aria-pressed="${S.profiles.has(p)}" title="${esc(d)}">${p}</button>`).join('');
 document.querySelectorAll('.tabs button').forEach(b=>b.setAttribute('aria-selected',b.dataset.v===view));document.querySelectorAll('.view').forEach(v=>v.classList.toggle('on',v.id===view));
 let g='',o='';for(const p of PATHS){if(p.g!==g){g=p.g;o+=`<h2>${g}</h2>`}o+=`<button data-path="${p.id}" aria-pressed="${p===P}">${esc(p.n)}</button>`}const l=$('#list'),s=l.scrollTop;l.innerHTML=o;l.scrollTop=s}
function row(id){const f=SERVICES[id];return`<tr><td><button data-id="${id}">${f.name}</button></td><td>${esc(NODES[id][2])}${f.oneshot?' <span style="color:var(--mute)">(runs once)</span>':''}</td><td class="src">${esc(f.file)}</td></tr>`}
const tbl=ids=>`<table><thead><tr><th>Service</th><th>What it does</th><th>Defined in</th></tr></thead><tbody>${ids.map(row).join('')}</tbody></table>`;
function drawServices(){const ids=Object.keys(SERVICES);let o=`<h2>Start what is selected above</h2><p>Every service without a profile starts too.</p><code>${!S.profiles.size?'Select at least one profile.':S.profiles.has('vector-store')&&!S.profiles.has('dev')?'Compose refuses vector-store without dev.':cmd()}</code><h2>Always on</h2><p>No profile. Started with any profile.</p>${tbl(ids.filter(i=>!SERVICES[i].profiles.length&&!GPU.includes(i)))}`;
 for(const [p,d] of PROFILES)o+=`<h2>${p}</h2><p>${esc(d)}.</p>${tbl(ids.filter(i=>SERVICES[i].profiles.includes(p)))}`;
 o+=`<h2>Separate GPU host</h2><p>Its own Compose project in gpu-host/, not a profile. Connect it with STRANDS_DECIDER_API_BASE. Your optional pii-assist vLLM server is not started by this repo at all.</p>${tbl(ids.filter(i=>GPU.includes(i)))}`;$('#services').innerHTML=o}
function drawNooks(q=''){const f=NOTES.filter(n=>n.join(' ').toLowerCase().includes(q.toLowerCase()));let g='',o='';for(const n of f){if(n[0]!==g){if(g)o+='</div>';g=n[0];o+=`<h2>${g}</h2><div class="nk">`}o+=`<div><b>${esc(n[1])}</b><p>${esc(n[2])}</p><button data-id="${n[3]}">${esc(label(n[3]))}</button> <span class="src">${esc(src(n[4]))}</span></div>`}
 $('#nk').innerHTML=f.length?o+'</div>':'<p>Nothing matches.</p>'}
function open(id){const f=SERVICES[id],nk=NOTES.filter(n=>n[3]===id),ps=PATHS.filter(p=>{const s={...S,...(p.fix||{}),profiles:new Set(PROFILES.map(x=>x[0]))};return['litellm-prod','litellm-dev'].some(gw=>trace(p,{...s,gw:p.fix&&p.fix.gw||gw,fault:'none'}).hops.some(h=>h.a===id||h.b===id))});
 $('#drawer').innerHTML=`<button class="x" aria-label="Close">Close</button><h2>${esc(label(id))}</h2><div>${esc(NODES[id][2])}</div>`+(f?`<dl><dt>Profile</dt><dd>${f.profiles.length?f.profiles.map(p=>`<code>${p}</code>`).join(' or '):GPU.includes(id)?'None. Runs in the gpu-host project.':'None. Always on.'}</dd><dt>Image</dt><dd>${esc(f.built?'Built here'+(f.image?': '+f.image:''):f.image||'')}</dd><dt>Networks</dt><dd>${esc((f.networks||[]).join(', ')||'none')}</dd>${f.needs&&f.needs.length?`<dt>Waits for</dt><dd>${esc(f.needs.map(n=>n[0]+(n[2]?' (if running)':'')).join(', '))}</dd>`:''}${f.mem?`<dt>Memory cap</dt><dd>${esc(f.mem)}</dd>`:''}${f.ports&&f.ports.length?`<dt>Host ports</dt><dd>${esc(f.ports.join(', '))}</dd>`:''}<dt>Defined in</dt><dd class="src">${f.file}</dd></dl>`:'<p>Outside this Compose stack.</p>')+(nk.length?`<h3>Nooks</h3><ul>${nk.map(n=>`<li><b>${esc(n[1])}.</b> ${esc(n[2])}</li>`).join('')}</ul>`:'')+(ps.length?`<h3>Paths through it</h3><ul>${ps.map(p=>`<li><button data-path="${p.id}">${esc(p.n)}</button></li>`).join('')}</ul>`:'');$('#drawer').hidden=false;$('#drawer .x').focus()}
function save(){const q=new URLSearchParams({p:P.id,h:H+1,v:view,on:[...S.profiles].join('.')});for(const c in CONTROLS)if(S[c]!==DEFAULTS[c])q.set(c,CONTROLS[c][1].findIndex(x=>x[0]===S[c]));history.replaceState(null,'','#'+q)}
function render(){T=trace(P,S);H=Math.max(0,Math.min(H,T.hops.length-1));drawChrome();drawTop();drawHop();if(view==='paths')drawMap();if(view==='services')drawServices();save()}
function step(d){H+=d;H=Math.max(0,Math.min(H,T.hops.length-1));drawHop();drawMap();save()}
let playing=0,voice=true;
function stop(){playing=0;Narrator.stop();document.querySelectorAll('.on[data-s]').forEach(e=>e.classList.remove('on'));$('#hop').setAttribute('aria-live','polite');$('#play').textContent='Play'}
function say(root,run){return new Promise(done=>{const els=[...$(root).querySelectorAll('[data-s]')];const next=i=>{if(playing!==run)return;els.forEach((e,k)=>e.classList.toggle('on',k===i&&voice));if(i>=els.length)return done();
 Narrator.say(els[i].textContent,{on:voice,rate:+$('#rate').value,done:()=>next(i+1)})};next(0)})}
let runs=0;async function play(){if(playing)return stop();const run=playing=++runs;$('#play').textContent='Pause';$('#hop').setAttribute('aria-live',voice?'off':'polite');if(H>=T.hops.length-1)step(-H);
 if(H===0&&voice)await say('#top',run);while(playing===run){await say('#hop',run);if(playing!==run)return;if(H>=T.hops.length-1)return stop();step(1)}}
document.addEventListener('click',e=>{const t=e.target.closest('button,.node');if(!t)return;const d=t.dataset;
 if(t.classList.contains('x')){$('#drawer').hidden=true}else if(d.path){$('#drawer').hidden=true;view='paths';pick(d.path)}else if(d.v){stop();view=d.v;$('#drawer').hidden=true;render()}else if(d.p){stop();S.profiles.has(d.p)?S.profiles.delete(d.p):S.profiles.add(d.p);render()}else if(d.h){stop();H=+d.h;step(0)}else if(d.id)open(d.id);
 else if(t.id==='prev'){stop();step(-1)}else if(t.id==='next'){stop();step(1)}else if(t.id==='play')play();else if(t.id==='voice'){stop();voice=!voice;t.textContent=voice?'Voice: on':'Voice: off';t.setAttribute('aria-pressed',voice)}else if(t.id==='theme')theme(document.documentElement.dataset.theme!=='dark')});
document.addEventListener('change',e=>{if(e.target.id==='pk')return pick(e.target.value);if(e.target.id==='rate')return;const c=e.target.dataset.c;if(!c)return;stop();S[c]=CONTROLS[c][1][+e.target.value][0];if(c==='gw')needs();render();const n=$(`[data-c=${c}]`);if(n)n.focus()});
document.addEventListener('keydown',e=>{if(e.key==='Escape')$('#drawer').hidden=true;if(e.target.matches('input,select'))return;const n=e.target.closest('.node');if(n&&(e.key==='Enter'||e.key===' ')){e.preventDefault();return open(n.dataset.id)}if(view!=='paths')return;if(e.key==='ArrowRight'){stop();step(1)}if(e.key==='ArrowLeft'){stop();step(-1)}});
function theme(d){document.documentElement.dataset.theme=d?'dark':'light';$('#theme').textContent=d?'Light':'Dark'}
theme(matchMedia('(prefers-color-scheme:dark)').matches);
$('#nooks').innerHTML='<h2>Behaviour that is easy to miss</h2><p>Each one names where it comes from in the repo.</p><input id="q" type="search" placeholder="Filter, for example: cache" aria-label="Filter nooks"><div id="nk"></div>';drawNooks();$('#q').addEventListener('input',e=>drawNooks(e.target.value));
function load(){const q=new URLSearchParams(location.hash.slice(1));for(const c in CONTROLS){const i=q.get(c);if(i!==null&&CONTROLS[c][1][+i])S[c]=CONTROLS[c][1][+i][0]}P=pathById(q.get('p'))||pathById('router');if(['paths','services','nooks'].includes(q.get('v')))view=q.get('v');if(q.get('on')!==null)S.profiles=new Set(q.get('on').split('.').filter(p=>PROFILES.some(x=>x[0]===p)));else needs();H=(+q.get('h')||1)-1;render()}
load();
