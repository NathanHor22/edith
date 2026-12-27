import * as T from 'three';
import {OrbitControls} from 'three/addons/controls/OrbitControls.js';
import {RoundedBoxGeometry} from 'three/addons/geometries/RoundedBoxGeometry.js';
const $=s=>document.querySelector(s),area=$('#area'),tag=$('#wait');
const scene=new T.Scene(),cam=new T.OrthographicCamera(-115,115,90,-90,.1,1700);
const r=new T.WebGLRenderer({antialias:true,alpha:true,preserveDrawingBuffer:true});
r.setPixelRatio(Math.min(2.5,Math.max(2,devicePixelRatio)));area.appendChild(r.domElement);
const ctl=new OrbitControls(cam,r.domElement);ctl.enablePan=false;ctl.enableZoom=false;
function light(x,y,z,s){const l=new T.DirectionalLight(0xffffff,s);l.position.set(x,y,z);scene.add(l)}
scene.add(new T.HemisphereLight(0xf3eeff,0xcac3ed,1.65));light(60,110,-80,2.35);light(-70,80,50,2);light(0,-10,90,.7);
const shell=new T.Group(),guts=new T.Group(),face=new T.Group(),cap=new T.Group(),keys=new T.Group(),unit=new T.Group(),cord=new T.Group();
scene.add(unit);unit.add(shell,guts,face,cap,keys,cord);
const mat=(color,metalness=.08,roughness=.58)=>new T.MeshStandardMaterial({color,metalness,roughness});
function satin(material){
 // Soft studio reflections for the optional trim. Geometry carries the actual bevels.
 material.onBeforeCompile=shader=>{
  shader.vertexShader='varying vec2 panelPoint;\n'+shader.vertexShader.replace('#include <begin_vertex>','#include <begin_vertex>\npanelPoint=position.xy;');
  shader.fragmentShader='varying vec2 panelPoint;\n'+shader.fragmentShader.replace('#include <color_fragment>',`#include <color_fragment>
  float f = (panelPoint.x*.87+panelPoint.y*.44)/95.0;
  float gleam = pow(.5+.5*cos(f*15.0-1.0),6.0);
  float lightness = .65+.33*sin(f*9.0+.85)+.8*gleam;
  diffuseColor.rgb *= lightness;
  diffuseColor.rgb += vec3(.09,.105,.14)*gleam;`);
 };
}
const cube=(g,x,y,z,w,h,d,c,rad=.6)=>{
 const m=new T.Mesh(new RoundedBoxGeometry(w,h,d,2,rad),mat(c));m.position.set(x,y,z);g.add(m);return m};
const tube=(points,c,rad=.62,g=guts)=>{
 const m=new T.Mesh(new T.TubeGeometry(new T.CatmullRomCurve3(points.map(v=>new T.Vector3(...v))),36,rad,10,false),mat(c));g.add(m);return m};
const trimGroup=new T.Group();unit.add(trimGroup);
const panel=new T.Mesh(new T.PlaneGeometry(86,54),new T.MeshBasicMaterial({transparent:true,alphaTest:.33}));
panel.position.set(0,-30,-.7);panel.rotation.y=Math.PI;unit.add(panel);
let color=0,index=0,sequence=0,mono=false;
function identity(){
 const screen=document.createElement('canvas');screen.width=screen.height=512;const c=screen.getContext('2d');
 c.fillStyle='#090718';c.fillRect(0,0,512,512);c.textAlign='center';
 for(let i=0;i<60;i++){let a=i*Math.PI/30;c.fillStyle=i===0?'#ff6c4b':i%5===0?'#f8e8ca':'#6a618d';c.beginPath();c.arc(256+211*Math.sin(a),256-211*Math.cos(a),i===0?9:i%5===0?5:3,0,Math.PI*2);c.fill()}
 c.fillStyle='#cbbee7';c.font='bold 34px sans-serif';c.fillText('E D I T H',256,165);
 c.fillStyle='#fff9eb';c.font='bold 90px sans-serif';c.fillText('Nathan',256,287);c.fillStyle='#fc835a';c.font='bold 28px sans-serif';c.fillText('D E M O',256,365);
 const tx=new T.CanvasTexture(screen);tx.colorSpace=T.SRGBColorSpace;
 const d=new T.Mesh(new T.PlaneGeometry(28.12,28.12),new T.MeshBasicMaterial({map:tx}));d.rotation.y=Math.PI;d.position.set(0,38.6,1.55);face.add(d);
 cube(face,0,38.6,2.62,40.55,40.55,2,0x0d0c17,1.4);
 cube(guts,0,38.6,7.8,40,39,1.6,0x205d83);
 cube(guts,0,38.6,5.2,31,32,3.2,0x252739);
 cube(guts,9,40,9.5,16,18,1.8,0x132127);
 cube(guts,-12,38,9.9,13,14,2.6,0xabc0c9);
 for(let i of [-1,1]){
  cube(guts,i*18.45,50.6,9.5,2.8,3.4,1.8,0xc4d1ce);
  cube(guts,i*11,21.5,10.1,7,4,3,0xe8dfc7);
  // Each example strap end is independent. The load bridge belongs to the front shell.
  let g=new T.Group();cord.add(g);g.position.set(i*33,59.85,0);
  const l=tube([[0,.25,7],[0,.15,-2],[0,6,-4.4],[0,13,0],[0,12,14],[0,5,19],[0,.2,14],[0,.25,7]],0xb89969,1.06,g);
  l.material.metalness=.62;
  cube(g,0,16,6,9,11,3,0x24212c,1.2);
  let ribbon=cube(g,i*2.5,39,6,11,44,1.3,0x171327);ribbon.rotation.z=-i*.125;
  for(let dx of [-3.65,3.65]){
    const line=cube(g,i*2.5+dx,39,5.29,.52,43,.21,0xd3976a);line.rotation.z=-i*.125
  }
 }
 for(let i of [-1,0,1])cube(guts,i*10,57.2,10.1,4.5,3,2.8,0x465455);
 cube(guts,0,-29,6.1,94,64,9,0xa8b6bb,3.6);
 cube(guts,42,-29,6.3,8,59,9,0xba8b49,2);
 cube(guts,36,34,7.8,27,40,10,0x15141d,4.5);
 cube(guts,36,34,12.85,19,25,.85,0x3d4148,2);
 cube(guts,-40.75,12.9,8,18,14,7.4,0x33343b,1);
 cube(guts,-49.9,12.9,8,.7,10,4.1,0xbac4c4,.33);
 cube(guts,-50.3,12.9,8,.4,8.6,3.2,0x1e2529,.2);
 cube(guts,-50.6,12.9,8,.45,6,.65,0xbac3c4,.2);
 cube(guts,-1.4,13.3,9,16,10.2,7,0x454451);
 cube(guts,0,19,9.4,9.6,3,3.3,0xa0a8ac);
 tube([[-6,13.3,8],[-15,11,8],[-25,11,8],[-32,12.9,8]],0x514d5e,1.62);
 for(let i of [-1,1]){
  let col=i>0?0xe4543e:0x232125;
  tube([[36+i,14,8],[33,9+i,8.6],[13,8+i,9.2],[11+i,21,11.6]],col);
  tube([[43+i,-7,10],[35,-3+i,11.2],[16,3+i,10.2],[9,6+i,10.1],[-11+i,7,12.3],[-11+i,21,11.7]],col)
 }
}
let keyMeshes={};
function paint(value){
 color=value;const skin=faceArt(Math.min(2,color),$('#name').value);const serial=++sequence;
 panel.visible=trimGroup.visible=value!==3;$('#save').disabled=value===3;
 document.querySelectorAll('[data-c]').forEach(el=>el.setAttribute('aria-pressed',+el.dataset.c===value));
 for(const [id,mesh] of Object.entries(keyMeshes)){
  mesh.material.color.set(value===3||mono?'#232337':id==='power'?colors[value][4]:colors[value][5]);
 }
 trimGroup.children.forEach(mesh=>{mesh.material.color.set(mono?'#383748':mesh.name==='crest'?['#ffe0a9','#a0dada','#c0b0ff'][color%3]:'#9895a1')});
 $('#sub').textContent=value===3?'Bare PETG · The sunburst and curved grille are printed into the shell.':colors[value][0]+' · The paper card slides into a separate printed frame. The display is a mockup.';
 if(!panel.visible){draw();return}
 const img=new Image();img.onload=()=>{
 if(serial!==sequence)return;
 const c=document.createElement('canvas');c.width=1920;c.height=1380;c.getContext('2d').drawImage(img,0,0,1920,1380);
 const tex=new T.CanvasTexture(c);tex.colorSpace=T.SRGBColorSpace;tex.anisotropy=4;
 if(panel.material.map)panel.material.map.dispose();
 panel.material.map=tex;panel.material.needsUpdate=true;draw();tag.hidden=true;
 };img.src='data:image/svg+xml;charset=utf-8,'+encodeURIComponent(skin)
}
const views=[
 [[-95,76,-490],158,177,'Drag to rotate. The scalloped center key controls power.'],
 [[0,0,-510],458,386,'Illustrated on a 430 mm shoulder span. The two slots take separate strap ends.'],
 [[0,0,-510],170,182,'All four outlines use the same scale. Dimensions exclude the strap and keys.'],
 [[20,85,440],154,163,'Back removed. The oval speaker sits beside the board. The lower block is a battery gauge.'],
 [[12,490,-80],176,78,'The body is 15.2 mm thick and the rails reach 17.4 mm. The side port needs a USB-C extension.'],
 [[-282,214,-395],220,224,'The lid lifts off. The three keys slide in separate tracks. Electronics are size references.']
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
function select(i){
 index=i;unit.rotation.z=i===4?-Math.PI/2:0;
 const [pos,w,h,hint]=views[i];const exploded=i===5;
 trimGroup.position.z=exploded?-36:0;panel.position.z=exploded?-19:-.7;
 cord.visible=i===0;cap.visible=i!==3;cap.position.z=exploded?92:0;guts.position.z=face.position.z=exploded?38:0;
 keys.position.y=exploded?19:0;ctl.target.set(0,exploded?5:0,exploded?43:8);cam.position.set(...pos).add(ctl.target);cam.zoom=1;
 ctl.enabled=![1,2].includes(i);ctl.update();$('#stage').classList.toggle('wear',i===1);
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
  const accent=k==='crest'||k==='frame';
  const m=new T.Mesh(geo,accent?mat(k==='crest'?0xd6c3a9:0x998f91,.28,.41):mat(k==='body'?0x1c1c29:k==='lid'?0x393642:0xe8c798));m.material.flatShading=true;
  m.name=k;if(accent)satin(m.material);
  (k==='body'?shell:k==='lid'?cap:accent?trimGroup:keys).add(m);if(!['body','lid','frame','crest'].includes(k))keyMeshes[k]=m;
 }
 identity();select(0);paint(0);
 ctl.addEventListener('change',draw);new ResizeObserver(()=>{size();draw()}).observe(area);
 document.querySelectorAll('[data-i]').forEach(b=>b.onclick=()=>select(+b.dataset.i));
 document.querySelectorAll('[data-c]').forEach(b=>b.onclick=()=>{if(index!==0)select(0);paint(+b.dataset.c)});
 $('#name').oninput=()=>{if(index!==0)select(0);paint(color===3?0:color)};
 $('#reset').onclick=()=>select(index);
 $('#mono').onclick=()=>{mono=!mono;$('#mono').setAttribute('aria-pressed',String(mono));select(0);paint(color===3?0:color)};
 $('#save').onclick=()=>{
  const a=document.createElement('a');a.download='Edith-'+colors[color][0]+'.svg';a.href=URL.createObjectURL(new Blob([faceArt(color,$('#name').value)],{type:'image/svg+xml'}));a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1800)};
 $('#paper').onclick=()=>{ $('#print').innerHTML='<div class="flat">Edith Orbit · 104 × 132 mm<br>Check the outline against your event pass.</div><p>Actual size · Disable page scaling. This bar should be 50 mm.</p><div class="rule"></div><p>Removable name card · 86 × 54 mm</p>'+faceArt(color===3?0:color,$('#name').value);window.print()};
}
start().catch(e=>{tag.textContent='Open the STEP file to inspect the design.';console.error(e)});
