const fs=require('fs'),es=require('esbuild'),path=require('path');
const dir=path.join(__dirname,"prototype"),read=f=>fs.readFileSync(f,'utf8');
const geom=JSON.parse(read(path.join(dir,'geometry.json')));
const compile=contents=>es.buildSync({stdin:{contents,resolveDir:__dirname},bundle:true,minify:true,write:false,format:'iife',target:'es2021'}).outputFiles[0].text.replace(/<\/script/gi,'<\\/script');
const original=read(process.argv[2] || 'edith-orbit-r4.html');
const sheet=original.match(/<script type="module">([\s\S]*?)<\/script>/)[1];
const skip=["front1","front2","front3","wall4","wall5","wall6","wall7","wall8","wall9","wall10","right18","left19","chin","runner22","runner23"];
const add=`const cad=${JSON.stringify(geom)};
for(const st of SPEC.steps) if(!st.kit) st.fade=0.63;
function build(p) {`;
const art=read(path.join(dir,'Vermilion-Card.svg'));
const mark=read(path.join(dir,'Vermilion-Label.svg'));
const change=`
  if(p.id==='paper'){
    const tex=new THREE.TextureLoader().load('data:image/svg+xml;charset=utf-8,'+encodeURIComponent(${JSON.stringify(art)}));tex.colorSpace=THREE.SRGBColorSpace;
    const f=new THREE.Mesh(new THREE.PlaneGeometry(86,54),mat(0xffffff,{map:tex}));f.rotation.y=Math.PI;f.position.z=-.21;g.add(f)
  }
  if(p.id==='tag'){
    const tx=new THREE.TextureLoader().load('data:image/svg+xml;charset=utf-8,'+encodeURIComponent(${JSON.stringify(mark)}));tx.colorSpace=THREE.SRGBColorSpace;
    const f=new THREE.Mesh(new THREE.PlaneGeometry(30,15),mat(0xffffff,{map:tx}));f.rotation.y=Math.PI;f.position.z=-.095;g.add(f)
  }
  const key=p.id;
  if(cad[key]){
    const [v,t]=cad[key], geometry=new THREE.BufferGeometry();
    geometry.setAttribute('position',new THREE.Float32BufferAttribute(v.flat(),3));geometry.setIndex(t.flat());geometry.computeVertexNormals();
    if(key==='body') p.position=[0,0,6.7];
    if(key==='lid') p.position=[0,0,12.125];
    geometry.translate(-p.position[0],-p.position[1],-p.position[2]);
    g.add(new THREE.Mesh(geometry,mat(col,{flatShading:true})))
  }else if(${JSON.stringify(skip)}.includes(p.id)){
    // The mesh already includes these portions of the shell.
  }else switch (p.shape) {`;
const code=sheet.replace('function build(p) {',()=>add).replace('switch (p.shape) {',()=>change).replace('0x8899aa, 1.1','0xbbcacc, 2.0');
let html=original.replace(/<script type="importmap">[\s\S]*?<\/script>/,'').replace(/<script type="module">[\s\S]*?<\/script>/,()=>'<script>'+compile(code)+'</script>');
html=html.replace('</head>','<style>:root{--accent:#c13a21}.callout{font-size:12px;padding:3px 8px}#stepname{font-size:24px}@media(max-width:760px){.callout{font-size:10px;padding:1px 4px}}</style></head>');
fs.writeFileSync(path.join(dir,'Assembly.html'),html);
console.log(html.length);
