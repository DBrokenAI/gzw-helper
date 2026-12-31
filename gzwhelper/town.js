// The 3D view of one high loot place. Shares the page's helpers (open, row, svg, L, S ...).
import * as T from '/lib/three.js';
import {OrbitControls} from '/lib/orbit.js';
const M=97.5,HEX={weapons:0xff7350,gear:0x64b1ff,valuables:0xc994ff,medical:0xff8fb3,ammo:0xd6bd84};
let solid=null,G=null;      // the building from your own walk, and the viewer for it
let gl,scene,cam,orbit,data,mid,you,labels=[],houses=[],marks=[],picked=null,hovered=null,running=0,follow=true,fly=null,host,tags;
const pos=(x,y,h=0)=>new T.Vector3((x-mid[0])*M,h,-(y-mid[1])*M);
function setup(){
  host=$('town');tags=$('tags');gl=new T.WebGLRenderer({antialias:true,powerPreference:'low-power'});gl.setPixelRatio(Math.min(devicePixelRatio,1.5));host.prepend(gl.domElement);
  cam=new T.PerspectiveCamera(42,1,2,4000);orbit=new OrbitControls(cam,gl.domElement);orbit.maxPolarAngle=1.42;orbit.minDistance=25;orbit.maxDistance=1400;orbit.enableDamping=true;orbit.addEventListener('start',()=>{follow=false;fly=null;$('t-follow').setAttribute('aria-pressed',false);kick()});orbit.addEventListener('change',kick);
  let down=null;gl.domElement.addEventListener('pointerdown',e=>down=[e.clientX,e.clientY]);
  gl.domElement.addEventListener('pointerup',e=>{if(down&&Math.hypot(e.clientX-down[0],e.clientY-down[1])<5)choose(hit(e));down=null});
  gl.domElement.addEventListener('pointermove',e=>{if(e.buttons)return;const h=hit(e);if(h!==hovered){hovered=h;gl.domElement.style.cursor=h?'pointer':'';paint()}});
  new ResizeObserver(size).observe(host)}
function size(){const w=host.clientWidth,h=host.clientHeight;if(!w||!h)return;gl.setSize(w,h,false);cam.aspect=w/h;cam.updateProjectionMatrix();kick()}
const ray=new T.Raycaster();
function hit(e){const q=gl.domElement.getBoundingClientRect();ray.setFromCamera(new T.Vector2((e.clientX-q.left)/q.width*2-1,1-(e.clientY-q.top)/q.height*2),cam);const h=ray.intersectObjects(houses.map(b=>b.mesh))[0];return h?h.object.userData:null}
function wipe(){if(!scene)return;if(solid){scene.remove(solid);solid.dispose?.();solid=null}scene.traverse(o=>{o.geometry?.dispose();for(const m of[o.material].flat())if(m){m.map?.dispose();m.dispose()}});scene=you=null;tags.replaceChildren();labels=[];houses=[];marks=[]}
const tag=(cls,text,p)=>{const e=el('div',cls,...text);tags.append(e);labels.push({e,p,w:0});return e};
export async function show(id,opts={}){
  if(!gl)setup();const d=await(await fetch('/town/'+id)).json();wipe();data=d;picked=hovered=null;follow=!!opts.follow;const[x0,y0,x1,y1]=d.ground;mid=[(x0+x1)/2,(y0+y1)/2];
  scene=new T.Scene();scene.background=new T.Color(0x0c0e0b);scene.fog=new T.Fog(0x0c0e0b,700,1700);
  scene.add(new T.HemisphereLight(0xe8f0ff,0x3a4030,1.9));const sun=new T.DirectionalLight(0xfff0d8,1.7);sun.position.set(-300,420,-300);scene.add(sun);
  const map=await new T.TextureLoader().loadAsync('/town/'+id+'.jpg');map.colorSpace=T.SRGBColorSpace;map.anisotropy=8;
  const W=(x1-x0)*M,H=(y1-y0)*M,floor=new T.Mesh(new T.PlaneGeometry(W,H),new T.MeshBasicMaterial({map,color:0x8f958a}));floor.rotation.x=-Math.PI/2;scene.add(floor);
  for(const b of d.buildings){
    const s=new T.Shape(b.shape.map(p=>new T.Vector2((p[0]-mid[0])*M,(p[1]-mid[1])*M))),g=new T.ExtrudeGeometry(s,{depth:b.h,bevelEnabled:false}),uv=g.attributes.uv,q=g.attributes.position;
    for(let i=0;i<uv.count;i++)uv.setXY(i,q.getX(i)/W+.5,q.getY(i)/H+.5);               // the roof keeps its own picture
    const c=new T.Color(...b.tone.map(v=>v/255)).convertSRGBToLinear().lerp(new T.Color(0xb9b6a8),.45);
    const mesh=new T.Mesh(g,[new T.MeshLambertMaterial({map,transparent:true}),new T.MeshLambertMaterial({color:c,transparent:true})]);mesh.rotation.x=-Math.PI/2;
    const edge=new T.LineSegments(new T.EdgesGeometry(g,30),new T.LineBasicMaterial({color:0x0c0e0b,transparent:true,opacity:.55}));mesh.add(edge);mesh.userData=b;b.mesh=mesh;b.edge=edge;
    b.best=b.chests.filter(i=>d.chests[i].top).length;houses.push(b);scene.add(mesh)}
  const cube=new T.BoxGeometry(1.7,1.2,1.2),stem=new T.CylinderGeometry(.13,.13,1,5);
  for(const[i,c]of d.chests.entries()){
    const b=d.buildings.find(b=>b.id===c.in),col=c.top?HEX[c.kind]:0x9aa38f,m=new T.Mesh(cube,new T.MeshBasicMaterial({color:col,transparent:true}));m.position.copy(pos(c.x,c.y,.7));if(!c.top)m.scale.setScalar(.6);m.renderOrder=3;c.mesh=m;c.b=b;scene.add(m);marks.push(c);
    if(c.top&&!b){const p=new T.Mesh(stem,new T.MeshBasicMaterial({color:col}));p.scale.y=6;p.position.copy(pos(c.x,c.y,3.6));scene.add(p)}}
  if(d.model)await real(d);
  // One label a building: what it is, and how much good loot it holds.
  for(const b of houses){const n={};for(const i of b.chests){const c=d.chests[i];if(c.top)n[c.kind]=(n[c.kind]||0)+1}
    if(!b.best&&!b.doors.length&&!b.names.length)continue;const t=tag('t3',[],pos(b.x,b.y,b.h+3));labels.at(-1).w=b.best*2+b.doors.length*2+(b.names.length?1:0);
    if(b.names.length)t.append(el('b','',b.names[0]));
    const r=el('span');for(const[k,,c]of KINDS)if(n[k])r.append(svg(k,15,c),String(n[k]));if(b.doors.length)r.append(svg('key',15,'var(--key)'),b.doors.length>1?String(b.doors.length):'');if(r.childNodes.length)t.append(r);t.onclick=()=>choose(b)}
  const held=new Set(houses.flatMap(b=>b.names));for(const a of d.names)if(!held.has(a.name)){tag('t3 plain',[a.name],pos(a.x,a.y,2));labels.at(-1).w=.5}
  const me3=new T.Group();const ring=new T.Mesh(new T.RingGeometry(.965,1,64),new T.MeshBasicMaterial({color:0x3ee577,transparent:true,opacity:.7,side:T.DoubleSide,depthTest:false}));ring.rotation.x=-Math.PI/2;ring.position.y=.4;
  const cone=new T.Mesh(new T.ConeGeometry(3,10,3),new T.MeshBasicMaterial({color:0x3ee577,depthTest:false}));cone.rotation.x=-Math.PI/2;cone.position.y=2.5;ring.renderOrder=cone.renderOrder=9;me3.add(ring,cone);me3.ring=ring;me3.cone=cone;scene.add(me3);
  const youTag=tag('t3 you',['You'],new T.Vector3());labels.at(-1).you=true;labels.at(-1).w=99;
  you=me3;$('t-note').hidden=!!d.model;$('t-real').hidden=!d.model;scene.fog=d.model?null:scene.fog;orbit.minDistance=25;orbit.maxDistance=1400;if(d.model)floor.position.y=-.5;
  $('t-name').textContent=region(d.name);const top=d.chests.filter(c=>c.top).length;$('t-sub').textContent=top+' top containers, '+d.chests.length+' in all, '+d.doors.length+' locked doors';
  $('t-follow').setAttribute('aria-pressed',follow);paint();size();
  if(d.model&&!opts.follow){stand(d);kick();return}
  const at=opts.follow&&S.position?pos(S.position.x,S.position.y):best(),far=opts.follow?170:Math.min(420,Math.max(110,(Math.max(W,H)-300)*.55));
  cam.position.copy(at).add(new T.Vector3(-60,900,500));orbit.target.copy(at);fly={at,to:at.clone().add(new T.Vector3(-far*.45,far*.75,far*.85)),t:performance.now(),from:cam.position.clone()};
  if(matchMedia('(prefers-reduced-motion:reduce)').matches){cam.position.copy(fly.to);fly=null}
  kick()}
// Loads the building that was rebuilt from your walk and marks what is in it.
async function real(d){
  G=G||await import('/lib/splats.js');const a=d.matrix,m=new T.Matrix4().set(...a[0],...a[2],...a[1].map(v=>-v),0,0,0,1),p=new T.Vector3(),q=new T.Quaternion(),s=new T.Vector3();m.decompose(p,q,s);       // east, north, up -> across, up, towards you
  const g=solid=new G.DropInViewer({sharedMemoryForWorkers:false,gpuAcceleratedSort:false,sphericalHarmonicsDegree:0,logLevel:G.LogLevel.None});scene.add(g);
  await g.addSplatScene('/place/'+d.model+'.ply',{format:G.SceneFormat.Ply,splatAlphaRemovalThreshold:5,showLoadingUI:false,progressiveLoad:false,position:p.toArray(),rotation:q.toArray(),scale:s.toArray()});
  for(const c of d.chests)if(!c.b){c.mesh.material.depthTest=false;c.mesh.renderOrder=8;c.mesh.material.color.set(HEX[c.kind]||0x64e0ff);c.mesh.scale.setScalar(.32);tag('t3',[c.box],pos(c.x,c.y,1.8));labels.at(-1).w=3}
  const[x0,y0,x1,y1]=d.ground,seen=new Set();
  for(const[id,t]of Object.entries(S.tasks))for(const w of[...(t.spots||[]),...(t.hunts||[]).flatMap(h=>(h.pts||[]).map(([x,y,n])=>({x,y,text:h.item+': '+n})))]){
    const k=id+w.x+','+w.y;if(w.x<x0||w.x>x1||w.y<y0||w.y>y1||seen.has(k))continue;seen.add(k);
    const b=new T.Mesh(new T.SphereGeometry(.55,16,12),new T.MeshBasicMaterial({color:0xffab2e,depthTest:false,transparent:true}));b.position.copy(pos(w.x,w.y,1.2));b.renderOrder=9;scene.add(b);
    const e=tag('t3 quest',[t.name],pos(w.x,w.y,2.4));e.title=w.text||'';e.onclick=()=>openTask(id);labels.at(-1).w=20}}
// Starts where the walk had the best view of the building, a little above your head.
function stand(d){const w=d.walk.filter(p=>Math.hypot(p[0],p[1])>14),p=w.at(-1)||[-20,-20,1.7],k=1.25;orbit.minDistance=4;orbit.maxDistance=220;orbit.target.set(0,1.5,0);cam.near=.2;cam.updateProjectionMatrix();cam.position.set(p[0]*k,Math.max(7,p[2]+5),-p[1]*k);fly=null}
function best(){const w=houses.filter(b=>b.best).sort((a,b)=>b.best-a.best)[0];return w&&data.worth?pos(w.x,w.y):new T.Vector3()}
function paint(){for(const b of houses){const on=b===picked,over=b===hovered,near=b.near,o=on||near?.16:over?.55:b.best?.72:.94;b.mesh.material.forEach(m=>{m.opacity=o;m.depthWrite=o>.9});b.edge.material.color.set(on?0xffab2e:near?0x3ee577:over?0xeef0e8:b.best?0xd9b27a:0x0c0e0b);b.edge.material.opacity=on||over||near?1:b.best?.7:.5}
  for(const c of marks){const seen=!c.b||c.b===picked||c.b===hovered||c.b.near;c.mesh.material.depthTest=!seen&&!c.top;c.mesh.material.opacity=seen?1:c.top?.85:0;c.mesh.visible=seen||c.top}
  kick()}
function choose(b){picked=b===picked?null:b;paint();if(!picked){shut();return}
  const n={};for(const i of b.chests){const c=data.chests[i],r=n[c.box]||(n[c.box]={...c,n:0});r.n++}
  const order=KINDS.map(k=>k[0]),rows=Object.values(n).sort((x,y)=>y.top-x.top||order.indexOf(x.kind)-order.indexOf(y.kind)||y.n-x.n).map(c=>row(c.kind||'bag',c.top?colour[c.kind]:'var(--dim)',c.box+(c.top?'':' (ordinary)'),'×'+c.n));
  const c={x:b.x,y:b.y};open(b.names[0]||'Building','Cell '+cell(c)+(S.position?', '+far(gap(S.position,c))+' from you':''),rows.length?rows:[row('bag','var(--dim)','No known containers in here')]);
  const keys=[...new Set(b.doors.flatMap(i=>L.doors[i].keys))];doorPics(keys);more('Keys for locked doors here',keys.map(keyRow));
  follow=false;$('t-follow').setAttribute('aria-pressed',false);const at=pos(b.x,b.y),d=Math.max(48,Math.sqrt(b.area)*2.3),way=cam.position.clone().sub(orbit.target).setY(0).normalize();fly={at,from:cam.position.clone(),was:orbit.target.clone(),to:at.clone().addScaledVector(way,d*.75).setY(d*.8),t:performance.now()};kick()}
export function hide(){cancelAnimationFrame(running);running=0;wipe();data=null}
export const current=()=>data?.id;
export function followMe(){follow=true;$('t-follow').setAttribute('aria-pressed',true);const at=pos(S.position.x,S.position.y);fly={at,from:cam.position.clone(),was:orbit.target.clone(),to:at.clone().add(cam.position.clone().sub(orbit.target).setLength(200)),t:performance.now()};if(fly.to.y<40)fly.to.y=60;kick()}
// Called whenever your dot moves.
export function moved(){if(!scene||!you||!S.position)return;const p=S.position,at=pos(p.x,p.y),g=S.guess;you.position.copy(at);you.ring.scale.setScalar(Math.max(4,g?g.off:12));you.cone.visible=true;you.ring.visible=!data.model||(g?g.off:12)<15;you.rotation.y=-(shown?shown.h:0)*Math.PI/180;
  let ch=false;for(const b of houses){const n=Math.hypot(b.x-p.x,b.y-p.y)*M<Math.sqrt(b.area)*.75+4;if(n!==!!b.near){b.near=n;ch=true}}if(ch)paint();
  if(follow&&!fly){const d=at.clone().sub(orbit.target);cam.position.add(d);orbit.target.copy(at)}kick()}
let dirty=0;function kick(){dirty=performance.now();if(!running&&scene)running=requestAnimationFrame(tick)}
let lastFrame=0;
function tick(n){if(!scene){running=0;return}if(n-lastFrame<30){running=requestAnimationFrame(tick);return}lastFrame=n;           // thirty pictures a second at most, none when nothing moves
  if(fly){const k=Math.min(1,(n-fly.t)/1100),e=1-(1-k)**3;cam.position.lerpVectors(fly.from,fly.to,Math.max(0,e));if(fly.was)orbit.target.lerpVectors(fly.was,fly.at,Math.max(0,e));if(k>=1)fly=null;dirty=performance.now()}
  orbit.update();gl.render(scene,cam);place3();running=n-dirty<(solid?1500:400)?requestAnimationFrame(tick):0}
const p3=new T.Vector3();
function place3(){const w=host.clientWidth,h=host.clientHeight,taken=[];
  for(const l of[...labels].sort((a,b)=>b.w-a.w)){if(l.you)l.p.copy(you.position).setY(8);p3.copy(l.p).project(cam);const x=(p3.x+1)/2*w,y=(1-p3.y)/2*h,off=p3.z>1||x<0||y<60||x>w||y>h-10;
    if(off){l.e.style.display='none';continue}l.e.style.display='';const W=l.W||(l.W=l.e.offsetWidth),H=l.H||(l.H=l.e.offsetHeight),q=[x-W/2,y-H,x+W/2,y];
    if(taken.some(t=>q[0]<t[2]&&q[2]>t[0]&&q[1]<t[3]&&q[3]>t[1])){l.e.style.display='none';continue}taken.push(q);l.e.style.transform=`translate(${Math.round(x-W/2)}px,${Math.round(y-H)}px)`}}
export const test=()=>({houses,marks,picked,cam,orbit,follow,labels,choose:i=>choose(houses[i]),info:gl.info.render});
