import * as T from 'three';
import {OrbitControls} from 'three/addons/controls/OrbitControls.js';
import {RoundedBoxGeometry} from 'three/addons/geometries/RoundedBoxGeometry.js';
const $=s=>document.querySelector(s),area=$('#area'),tag=$('#wait');
const scene=new T.Scene(),cam=new T.OrthographicCamera(-115,115,90,-90,.1,1700);
const r=new T.WebGLRenderer({antialias:true,alpha:true,preserveDrawingBuffer:true});
r.setPixelRatio(Math.min(2.5,Math.max(2,devicePixelRatio)));area.appendChild(r.domElement);
const ctl=new OrbitControls(cam,r.domElement);ctl.enablePan=false;ctl.enableZoom=false;
function light(x,y,z,s){const l=new T.DirectionalLight(0xffffff,s);l.position.set(x,y,z);scene.add(l)}
scene.add(new T.HemisphereLight(0xfffefa,0xc7d1dd,1.49));light(60,100,-95,2.17);light(-80,60,65,2.5);light(-100,-25,5,.87);light(0,-10,90,1.2);
const shell=new T.Group(),guts=new T.Group(),face=new T.Group(),cap=new T.Group(),keys=new T.Group(),unit=new T.Group(),cord=new T.Group();
scene.add(unit);unit.add(shell,guts,face,cap,keys,cord);
const mat=(color,metalness=.08,roughness=.58)=>new T.MeshStandardMaterial({color,metalness,roughness});
function satin(material){
 // Soft studio reflections for the optional trim. Geometry carries the actual bevels.
 material.onBeforeCompile=shader=>{
  shader.vertexShader='varying vec2 panelPoint;\n'+shader.vertexShader.replace('#include <begin_vertex>','#include <begin_vertex>\npanelPoint=position.xy;');
  shader.fragmentShader='varying vec2 panelPoint;\n'+shader.fragmentShader.replace('#include <color_fragment>',`#include <color_fragment>
  float f = (panelPoint.x*.65+panelPoint.y*.44)/85.0;
  float gleam = pow(.5+.5*cos(f*8.5-1.25),7.);
  float lightness = .70+.1*sin(f*3.0+.85)+.47*gleam;
  diffuseColor.rgb *= lightness;
  diffuseColor.rgb += vec3(.004,.0045,.005)*gleam;`);
 };
}
const cube=(g,x,y,z,w,h,d,c,rad=.6)=>{
 const m=new T.Mesh(new RoundedBoxGeometry(w,h,d,2,rad),mat(c));m.position.set(x,y,z);g.add(m);return m};
const tube=(points,c,rad=.62,g=guts)=>{
 const m=new T.Mesh(new T.TubeGeometry(new T.CatmullRomCurve3(points.map(v=>new T.Vector3(...v))),36,rad,10,false),mat(c));g.add(m);return m};
const trimGroup=new T.Group();unit.add(trimGroup);
const panel=new T.Mesh(new T.PlaneGeometry(86,54),new T.MeshBasicMaterial({transparent:true,alphaTest:.33}));
panel.position.set(0,-30,-.7);panel.rotation.y=Math.PI;unit.add(panel);
const decal=new T.Mesh(new T.PlaneGeometry(30,15),new T.MeshBasicMaterial({transparent:true,alphaTest:.33}));
decal.position.set(19.5,14.65,-1.54);decal.rotation.y=Math.PI;trimGroup.add(decal);
let color=0,index=0,sequence=0,mono=false;
function identity(){
 const screen=document.createElement('canvas');screen.width=screen.height=512;const c=screen.getContext('2d');
 c.fillStyle='#080b0e';c.fillRect(0,0,512,512);c.textAlign='center';
 const white='#edeee8',red='#fb4028',grey='#8a9ca0';
 for(let i=0;i<=96;i++){
  c.save();c.translate(256,251);c.rotate((i/96-.5)*4.78);
  c.fillStyle=i>78?red:i%8===0?white:grey;
  c.fillRect(i%8===0?-4:-1,-225,i%8===0?8:3,i%8===0?25:12);c.restore();
 }
 c.lineWidth=8;c.strokeStyle=red;c.beginPath();c.arc(256,251,185,Math.PI*.76,Math.PI*1.65);c.stroke();
 c.strokeStyle='#42494d';c.beginPath();c.arc(256,251,185,Math.PI*1.67,Math.PI*2.24);c.stroke();
 c.save();c.translate(153,151);c.scale(1.51,1.51);c.fillStyle=white;c.fill(new Path2D('M0 92 33 4H157L135 26H60L55 39H123L102 60H47L43 71H101L80 92Z'));c.restore();
 c.fillStyle=white;c.font='italic 900 46px Arial';c.fillText('E D I T H',250,356);
 c.fillStyle=red;c.fillRect(189,380,135,7);
 c.fillStyle=grey;c.font='bold 27px monospace';c.fillText('STANDBY',256,459);
 const tx=new T.CanvasTexture(screen);tx.colorSpace=T.SRGBColorSpace;
 const d=new T.Mesh(new T.PlaneGeometry(28.12,28.12),new T.MeshBasicMaterial({map:tx}));d.rotation.y=Math.PI;d.position.set(-29.4,26.5,1.55);face.add(d);
 cube(face,-29.4,26.5,2.62,40.55,40.55,2,0x101418,1.4);
 cube(guts,-29.4,26.5,7.8,39,40,1.6,0x216273);
 cube(guts,-29.4,26.5,5.2,32,31,3.2,0x273037);
 cube(guts,-30,35.5,9.5,18,16,1.8,0x132127);
 cube(guts,-30,14.5,9.9,14,13,2.6,0xabc0c9);
 for(let i of [-1,1]){
  cube(guts,-17.4,26.5+i*18.45,9.5,3.4,2.8,1.8,0xc4d1ce);
  cube(guts,-46.5,26.5+i*11,10.1,4,7,3,0xe8dfc7);
  // Each example strap end is independent. The load bridge belongs to the front shell.
  let g=new T.Group();cord.add(g);g.position.set(i*33,59.85,0);
  const l=tube([[0,.25,7],[0,.15,-2],[0,6,-4.4],[0,13,0],[0,12,14],[0,5,19],[0,.2,14],[0,.25,7]],0xbfc4c8,1.06,g);
  l.material.metalness=.62;
  cube(g,0,16,6,9,11,3,0x232529,1.2);
  let ribbon=cube(g,i*2.5,39,6,11,44,1.3,0x1b1e21);ribbon.rotation.z=-i*.125;
  for(let dx of [-3.65,3.65]){
    const line=cube(g,i*2.5+dx,39,5.29,.52,43,.21,0xe53420);line.rotation.z=-i*.125
  }
 }
 for(let i of [-1,0,1]){
  cube(guts,-12.15,26.5+10*i,10.1,4,4.5,2.8,0x465455);
  plungers.push(cube(guts,-9.85,26.5+10*i,10.1,1.10,2.7,2.2,0xdab787,.22));
 }
 cube(cpack,0,-29,6.1,94,64,9,0xa8b6bb,3.6);
 cube(cpack,42,-29,6.3,8,59,9,0xba8b49,2);
 cube(guts,28,40.8,7.8,40,27,10,0x15161a,4.5);
 cube(guts,28,40.8,12.85,25,19,.85,0x3d4148,2);
 cube(guts,-46.8,26.5,10.25,7.2,9.5,3.3,0xb2b8b7,.4);
 cube(guts,-50.38,26.5,10.25,.10,8.5,2.66,0x111516,.04);
 cube(guts,-50.45,26.5,10.25,.13,6.4,.67,0x939ea1,.05);
 // The removable lead below is completely external to the board.
 cube(cable,-60,26.5,10.25,19,15,7,0x36393b,1.9);
 cube(cable,-73,26.5,10.25,9,7,6,0x27292a,1.5);
 cube(cable,-47.5,26.5,10.25,6,8.22,2.48,0xbec5cc,.64);
 tube([[-74,26.5,10.25],[-85,26.5,10.25],[-104,22,12],[-136,6,12]],0x27292a,2.1,cable);
 for(let i of [-1,1]){
  let col=i>0?0xe4543e:0x232125;
  tube([[8,33+i,6],[3,36+i,5],[1,43+i,8],[-6,49+i,10],[-24,48.5+i,11],[-46,46+i,11.5],[-46,37.5+i,11.9]],col,.57,routes);
 }
}
const cpack=new T.Group(),cable=new T.Group(),routes=new T.Group(),plungers=[];unit.add(cable);guts.add(routes,cpack);
let keyMeshes={};
async function mapSVG(plane,svg,w,h,serial){
 const img=new Image();img.src='data:image/svg+xml;charset=utf-8,'+encodeURIComponent(svg);
 await img.decode();if(serial!==sequence)return;
 const canvas=document.createElement('canvas');canvas.width=w;canvas.height=h;canvas.getContext('2d').drawImage(img,0,0,w,h);
 const tex=new T.CanvasTexture(canvas);tex.colorSpace=T.SRGBColorSpace;tex.anisotropy=8;
 if(plane.material.map)plane.material.map.dispose();
 plane.material.map=tex;plane.material.needsUpdate=true;
}
async function paint(value){
 color=value;const n=$('#name').value,i=value===3?0:value,serial=++sequence,p=colors[i];
 panel.visible=trimGroup.visible=value!==3&&index!==6;$('#save').disabled=value===3;
 document.querySelectorAll('[data-c]').forEach(el=>el.setAttribute('aria-pressed',+el.dataset.c===value));
 const resin=mono?'#34383b':p[1];
 shell.children[0].material.color.set(resin);cap.children[0].material.color.set(mono?resin:p[2]);
 for(const [id,mesh] of Object.entries(keyMeshes))mesh.material.color.set(mono?resin:id==='power'?p[4]:p[5]);
 for(const mesh of trimGroup.children)if(mesh!==decal)mesh.material.color.set(mono?resin:p[2]);
 $('#sub').textContent=value===3?'Bare shell with recessed stripes · 15.2 mm deep':(mono?'Single spool in graphite':p[0])+'  /  Paper card and optional label. Display artwork is a mockup.';
 if(index===6)pressKey(null);
 tag.hidden=true;
 if(panel.visible)await Promise.all([mapSVG(panel,faceArt(i,n),1720,1080,serial),mapSVG(decal,labelArt(i),900,450,serial)]);
 draw()
}
const views=[
 [[113,79,-490],144,162,'Drag to rotate  /  USB-C on the right · Power on the left'],
 [[0,0,-510],458,386,'Illustrated on a 430 mm shoulder span. The two slots take separate strap ends.'],
 [[0,0,-510],170,182,'All four outlines use the same scale. Dimensions exclude the strap and keys.'],
 [[20,85,440],154,163,'Back removed. The oval speaker sits beside the board. The lower block is a battery gauge.'],
 [[-421,75,-228],99,76,'Native USB-C · Right side · Test gauge for a 15 × 7 mm plug shoulder'],
 [[-282,214,-395],220,224,'Cover, push bars and visor separated. Electronics are fit gauges.'],
 [[0,0,-490],154,95,'Hold to press 0.85 mm · Keys on the left, direct USB-C on the right']
];
function size(){
 const w=area.clientWidth,h=area.clientHeight,aspect=w/h,span=Math.max(views[index][1],views[index][2]*aspect);
 cam.left=-span/2;cam.right=span/2;cam.bottom=-span/aspect/2;cam.top=span/aspect/2;cam.updateProjectionMatrix();r.setSize(w,h);
 if(index===1){
 const bg=$('#bg');bg.style.top=(area.offsetTop+h/2-264*w/span)+'px';bg.style.left=(area.offsetLeft+w/2-300*w/span)+'px';bg.style.height=(600*w/span)+'px';bg.style.width=bg.style.height;
 bg.innerHTML=shirt;
 }else $('#bg').innerHTML='';
}
function draw(){r.render(scene,cam)}
function pressKey(k){
 for(const [j,n] of ['minus','power','plus'].entries()){
  if(!keyMeshes[n])continue;
  keyMeshes[n].position.x=k===n?-.85:0;plungers[j].position.x=k===n?-10.35:-9.85;
  if(index===6)keyMeshes[n].material.color.set(k===n?'#ffbb33':n==='power'?'#ed3724':'#535a5e');
 }
 draw()
}
function select(i){
 pressKey(null);index=i;unit.rotation.z=0;
 const [pos,w,h,hint]=views[i];const exploded=i===5;
 trimGroup.position.z=exploded?-36:0;panel.position.z=exploded?-19:-.7;
 const cutaway=i===6;
 $('#action').hidden=!cutaway;$('#dock').hidden=i!==4;$('#dock').textContent='Insert cable';
 cable.visible=i===4||cutaway;cable.position.x=i===4?-29:0;
 cpack.visible=shell.visible=face.visible=routes.visible=!cutaway;
 cord.visible=i===0;cap.visible=i!==3&&!cutaway;cap.position.z=exploded?92:0;guts.position.z=face.position.z=exploded?38:0;
 keys.position.x=exploded?39:0;keys.position.z=exploded?45:0;
 trimGroup.visible=panel.visible=color!==3&&!cutaway;
 const resin=mono?'#34383b':colors[color%3][1];
 for(const [n,k] of Object.entries(keyMeshes))k.material.color.set(mono?resin:n==='power'?colors[color%3][4]:colors[color%3][5]);
 if(cutaway)pressKey(null);
 ctl.target.set(cutaway?-11:i===4?-44:0,cutaway?28:i===4?24:exploded?5:0,exploded?43:8);cam.position.set(...pos).add(ctl.target);cam.zoom=1;
 ctl.enabled=![1,2,6].includes(i);ctl.update();$('#stage').classList.toggle('wear',i===1);
 area.style.visibility=i===2?'hidden':'visible';area.style.cursor=ctl.enabled?'grab':'default';
 $('#sizes').style.display=i===2?'flex':'none';$('#compare').style.display=i===2?'flex':'none';
 $('#compare').innerHTML=i===2?comparison:'';
 $('#reset').style.visibility=i===2?'hidden':'visible';
 $('#notice').textContent=hint;size();draw();
 document.querySelectorAll('[data-i]').forEach(b=>b.setAttribute('aria-pressed',+b.dataset.i===i))
}
async function start(){
 const bin=Uint8Array.from(atob("PACKED"),c=>c.charCodeAt(0));
 const meshes=await new Response(new Blob([bin]).stream().pipeThrough(new DecompressionStream('gzip'))).json();
 for(const [k,[vs,fs]] of Object.entries(meshes)){
  const geo=new T.BufferGeometry();geo.setAttribute('position',new T.Float32BufferAttribute(vs.flat(),3));geo.setIndex(fs.flat());geo.computeVertexNormals();
  const accent=k==='visor'||k==='frame';
  const m=new T.Mesh(geo,accent?mat(0x222426,.13,.48):mat(k==='body'?0xe83122:k==='lid'?0x2d3238:0xf6f3ed));m.material.flatShading=true;
  m.name=k;if(accent)satin(m.material);
  (k==='body'?shell:k==='lid'?cap:accent?trimGroup:keys).add(m);if(!['body','lid','frame','visor'].includes(k))keyMeshes[k]=m;
 }
 identity();select(0);paint(0);
 ctl.addEventListener('change',draw);new ResizeObserver(()=>{size();draw()}).observe(area);
 document.querySelectorAll('[data-i]').forEach(b=>b.onclick=()=>select(+b.dataset.i));
 document.querySelectorAll('[data-c]').forEach(b=>b.onclick=()=>{if(index!==0)select(0);paint(+b.dataset.c)});
 $('#name').oninput=()=>{if(index!==0)select(0);paint(color===3?0:color)};
 document.querySelectorAll('[data-key]').forEach(b=>{
  b.onpointerdown=e=>{b.setPointerCapture(e.pointerId);pressKey(b.dataset.key)};
  b.onlostpointercapture=()=>pressKey(null);
  b.onkeydown=e=>{if(e.key===' '||e.key==='Enter'){e.preventDefault();pressKey(b.dataset.key)}};
  b.onblur=b.onkeyup=()=>pressKey(null)
 });
 $('#dock').onclick=()=>{cable.position.x=cable.position.x<0?0:-29;$('#dock').textContent=cable.position.x<0?'Insert cable':'Unplug';draw()};
 $('#reset').onclick=()=>select(index);
 $('#mono').onclick=()=>{mono=!mono;$('#mono').setAttribute('aria-pressed',String(mono));select(0);paint(color===3?0:color)};
 $('#save').onclick=()=>{
  const a=document.createElement('a');a.download='Edith-'+colors[color][0]+'.svg';a.href=URL.createObjectURL(new Blob([artwork(color,$('#name').value)],{type:'image/svg+xml'}));a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1800)};
 $('#paper').onclick=()=>{ $('#print').innerHTML='<div class="flat">Edith Orbit · 104 × 132 mm<br>Check the outline against your event pass.</div><p>Actual size · Disable page scaling. This bar should be 50 mm.</p><div class="rule"></div><p>Card 86 × 54 mm &nbsp; / &nbsp; Visor label 30 × 15 mm</p>'+artwork(color===3?0:color,$('#name').value);window.print()};
}
start().catch(e=>{tag.textContent='Open the STEP file to inspect the design.';console.error(e)});
