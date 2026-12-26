// Structure checks of docs/visual-guides/, run by test_visual_guides.py and by hand:
//   node scripts/tests/visual_guides_check.mjs
// It loads the guides' own scripts and walks every step of every story and
// every combination of the map's conditions. Exit 1 lists what is wrong.
import fs from 'node:fs';
const read=name=>fs.readFileSync(new URL('../../docs/visual-guides/assets/'+name,import.meta.url),'utf8');
const load=(names,result)=>new Function(names.map(read).join('\n')+`;return ${result}`)();
const errors=new Set(),fail=text=>errors.add(text);
// The scripts of a page share one scope, so a name declared twice stops the page.
for(const page of ['prod-user-guide.html','dev-user-guide.html','inference-map.html']){
 const html=fs.readFileSync(new URL('../../docs/visual-guides/'+page,import.meta.url),'utf8');
 const scripts=[...html.matchAll(/<script src="assets\/([^"]+)"/g)].map(m=>m[1]);
 try{new Function(scripts.map(read).join('\n'))}catch(error){fail(`${page}: its scripts do not load together: ${error.message}`)}
}
const SOURCE=/^[\w.\/-]+\.\w+\|./;

for(const name of ['prod','dev']){
 const guide=load([name+'-guide.js'],'GUIDE'),at=(v,k)=>`${name}-guide.js, ${v} step ${k+1}`;
 if(guide.choice.options.length<2||guide.choice.options.length>3)fail(`${name}-guide.js: use 2 or 3 stories`);
 for(const [value] of guide.choice.options){
  const steps=guide.steps(value);
  if(steps.length<4||steps.length>6)fail(`${name}-guide.js, ${value}: use 4 to 6 steps`);
  steps.forEach((step,k)=>{
   if(step.text.split(/\s+/).length>36)fail(`${at(value,k)}: at most 36 words`);
   if(!step.src?.length||!step.src.every(s=>SOURCE.test(s)))fail(`${at(value,k)}: every step names its sources as 'file|exact text'`);
   if(step.card&&step.card.text.length>15)fail(`${at(value,k)}: card text is at most 15 characters`);
   const svg=guide.scene(value,k,step);
   if(/undefined|NaN/.test(svg))fail(`${at(value,k)}: the picture has an undefined value`);
   if(/#[0-9a-f]{3,8}\b/i.test(svg))fail(`${at(value,k)}: use the CSS colour variables, so dark mode works`);
   for(const part of step.focus)if(!svg.includes(`data-part="${part}"`))fail(`${at(value,k)}: "${part}" is not in the picture`);
  });
 }
}

const {SERVICES,NODES,OUTSIDE,PATHS,CONTROLS,DEFAULTS,PROFILES,NOTES,trace,effective}=load(['map-services.js','map-paths.js','map-notes.js'],'{SERVICES,NODES,OUTSIDE,PATHS,CONTROLS,DEFAULTS,PROFILES,NOTES,trace,effective}');
for(const id in SERVICES){
 if(!NODES[id])fail(`map-paths.js: place the service "${id}" in NODES`);
 for(const profile of SERVICES[id].profiles)if(!PROFILES.some(p=>p[0]===profile))fail(`map-paths.js: describe the profile "${profile}" in PROFILES`);
}
for(const id in NODES)if(!SERVICES[id]&&!OUTSIDE[id])fail(`map-paths.js: "${id}" is neither a service nor in OUTSIDE`);
const boxes=Object.entries(NODES).map(([id,[column,row,,height=1]])=>({id,column,top:row*53,bottom:row*53+40+(height-1)*53}));
for(const a of boxes)for(const b of boxes)if(a.id<b.id&&a.column===b.column&&a.top<b.bottom+6&&b.top<a.bottom+6)fail(`map-paths.js: "${a.id}" and "${b.id}" overlap`);
for(const [,title,,node,source] of NOTES){if(node&&!NODES[node])fail(`map-notes.js, ${title}: unknown service "${node}"`);if(!SOURCE.test(source))fail(`map-notes.js, ${title}: name its source`)}
let traces=0;const used=new Set();
for(const path of PATHS){
 const walk=(i,settings)=>{
  if(i<path.c.length){for(const [value] of CONTROLS[path.c[i]][1])walk(i+1,{...settings,[path.c[i]]:value});return}
  for(const extra of [[],['lens'],PROFILES.map(p=>p[0])]){
   settings.profiles=new Set([...path.need(effective(path,settings)),...extra]);
   const result=trace(path,settings);traces++;
   if(!result.hops.length)fail(`map-paths.js, ${path.id}: no steps`);
   if(result.end==='blocked')fail(`map-paths.js, ${path.id}: its own profiles do not start what it needs: ${result.hops.at(-1).detail}`);
   for(const hop of result.hops){
    used.add(hop.a);used.add(hop.b);
    if(!NODES[hop.a]||!NODES[hop.b])fail(`map-paths.js, ${path.id}: unknown service in ${hop.a} to ${hop.b}`);
    if(!hop.title)fail(`map-paths.js, ${path.id}: a step has no title`);
    if(!(hop.ref&&(hop.ref.startsWith('svc:')?SERVICES[hop.ref.slice(4)]:SOURCE.test(hop.ref))))fail(`map-paths.js, ${path.id}, ${hop.title}: name its source`);
   }
  }
 };
 walk(0,{...DEFAULTS});
}
for(const id in SERVICES)if(!used.has(id))fail(`map-paths.js: no path uses "${id}"`);
if(errors.size){console.error([...errors].join('\n'));process.exit(1)}
console.log(`PASS: 2 guides, ${PATHS.length} paths, ${traces} traces, ${Object.keys(SERVICES).length} services, ${NOTES.length} notes`);
