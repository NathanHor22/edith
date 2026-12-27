const fs=require('fs'),z=require('zlib'),es=require('esbuild'),path=require('path');
const dir=process.argv[2]||path.join(__dirname,'prototype'),read=f=>fs.readFileSync(path.join(dir,f),'utf8');
const geom=JSON.parse(read('geometry.json'));
const blob=o=>z.gzipSync(JSON.stringify(o),{level:8}).toString("base64");
const data=blob(Object.fromEntries(['body','lid','minus','plus','power','frame','visor'].map(k=>[k,geom[k]])));
const compile=contents=>es.buildSync({stdin:{contents,resolveDir:__dirname},bundle:true,minify:true,write:false,format:'iife',target:'es2021'}).outputFiles[0].text.replace(/<\/script/gi,'<\\/script');
let input=read('../art.js')+'\n'+read('../scale.js')+'\n'+read('../scene.js');
let source=read('../design.html');
for(let [i,c] of process.argv.includes('--test')?[[0,0],[1,0],[2,0],[3,0],[4,0],[5,0],[6,0],[0,1],[0,2],[0,3]]:[[0,0]]){
 const html=source.replace('/*BUNDLE*/',()=>compile(input.replace('PACKED',data).replace('identity();select(0);paint(0);','identity();select('+i+');paint('+c+');')));
 fs.writeFileSync(i||c?'r4-orbit'+i+c+'.html':path.join(dir,'Edith-Orbit.html'),html);
}
const vm=require('vm');
const g=vm.runInNewContext(read('../art.js')+';[0,1,2].map(i=>[faceArt(i),labelArt(i),artwork(i)])',{document:{createElement:()=>({getContext:()=>({measureText:()=>({width:672})})})}});
g.forEach((set,i)=>set.forEach((s,k)=>fs.writeFileSync(path.join(dir,['Vermilion','Ceramic','Carbon'][i]+['-Card','-Label',''][k]+'.svg'),s)));
