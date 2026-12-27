// R4 colour studies, with all printable graphics in physical units.
// Name, shell, visor, paper, power, markings, text, printed spot colour, label ink.
const colors=[
 ['Vermilion','#eb3020','#25282b','#f2f1e9','#ecece2','#111519','#14171a','#ed3323','#f4f3ea'],
 ['Ceramic','#e9e7dd','#333639','#202326','#ff6126','#282c30','#efeee5','#ff642d','#f9f7ed'],
 ['Carbon','#34393d','#17191a','#d5fb35','#d3ff28','#d1d1c9','#111519','#151919','#d7fc3a']
];
function xml(s){return s.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;')}
function svg(w,h,content){return `<svg xmlns="http://www.w3.org/2000/svg" width="${w}mm" height="${h}mm" viewBox="0 0 ${w*10} ${h*10}" font-family="Arial,Helvetica,sans-serif">${content}</svg>`}
// The slotted E is a single vector master shared by the paper insert and display mockup.
const emblem='<path d="M0 92 33 4H157L135 26H60L55 39H123L102 60H47L43 71H101L80 92Z"/>';
const word='<path d="M0 0H43L38 9H13V13H36V21H13V25H44L38 34H0ZM47 0H82L91 8V26L82 34H47ZM60 9V25H75L78 22V12L75 9ZM96 0H109V34H96ZM114 0H156V10H142V34H129V10H114ZM161 0H174V12H191V0H204V34H191V22H174V34H161Z" fill-rule="evenodd"/>';
function strokes(x,y,n,h,dx,w,skew){
 return `<g transform="translate(${x} ${y}) skewX(${skew})">${Array.from({length:n},(_,i)=>'<rect x="'+(i*dx)+'" width="'+w+'" height="'+h+'"/>').join('')}</g>`
}
function faceArt(i=0,n='Nathan'){
 let [,shell,trim,paper,,,ink,spot]=colors[i];
 const name=xml((n.trim()||'Nathan').toUpperCase());
 const ctx=document.createElement('canvas').getContext('2d');ctx.font='900 180px "Arial Black",Arial,sans-serif';
 const width=ctx.measureText((n.trim()||'Nathan').toUpperCase()).width;
 let length=Math.round(Math.min(713,width*1.04));
 return svg(86,54,`
 <rect width="860" height="540" rx="14" fill="${paper}"/>
 <g fill="${ink}"><g transform="translate(67 47) skewX(-16)">${word}</g>
 <text x="299" y="76" font-family="Arial,sans-serif" font-size="24" font-weight="bold" letter-spacing="5">ORBIT</text>
 <path d="M60 112H800V116H60Z"/>
 <text x="799" y="77" font-weight="bold" font-size="21" text-anchor="end" letter-spacing="3">エディス</text>
 <text transform="translate(47 301) skewX(-12)" textLength="${length}" lengthAdjust="spacingAndGlyphs" font-family="Arial Black,Arial,sans-serif" font-size="180" font-weight="900" stroke="${ink}" stroke-width="2.5" letter-spacing="-6">${name}</text>
 <path d="M60 351H800V355H60Z"/>
 <text x="60" y="403" font-size="23" font-weight="bold" letter-spacing="3.2">PILOT</text>
 <text x="181" y="403" font-family="Consolas,monospace" font-size="24">/ 04</text>
 <path d="M61 431H256V438H61Z"/>
 ${strokes(293,386,6,52,14,6,-24)}
 </g>
 <g fill="${spot}"><path d="M528 376H860V542H453Z"/>
 <path d="M502 376H516L441 542H427Z M477 376H490L415 542H402Z"/></g>
 <g fill="${i===2?paper:'#fbfaf4'}" transform="translate(680 391) scale(.77)">${emblem}</g>`)
}
function labelArt(i=0){
 const [,,trim,,,,,,ink]=colors[i],signal=i===2?ink:colors[i][7];
 return svg(30,15,`<rect width="300" height="150" rx="10" fill="${trim}"/>
 <g fill="${ink}">
 <text x="9" y="34" font-weight="bold" font-size="24" letter-spacing="4">TYPE</text>
 <path d="M9 47H107V51H9Z"/>
 <g transform="translate(148 13) skewX(-11) scale(.84 .91)" fill-rule="evenodd">
 <path d="M0 18 16 0H66L79 14V118L63 134H11L0 120ZM28 27V107H51V27ZM86 89L127 0H166V79H176V106H166V134H137V106H86ZM115 79H137V32Z"/>
 </g>
 <text x="8" y="131" font-weight="bold" letter-spacing="2.8" font-size="23">ORBIT</text>
 </g>
 <path fill="${signal}" d="M20 67H112L100 99H8Z"/>`)
}
function artwork(i=0,n='Nathan'){
 return svg(123,54,faceArt(i,n)+labelArt(i).replace('<svg ','<svg x="930" y="0" ').replace('width="30mm" height="15mm"','width="300" height="150"')).replace('width="86mm" height="54mm"','width="860" height="540"')
}
