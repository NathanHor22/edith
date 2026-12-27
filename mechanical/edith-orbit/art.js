// One vector drawing drives the printed die line and the 3D texture.
const colors=[
  ['Ember','#160915','#530e26','#aa1435','#ff382a','#ffbb54','#fff4d9'],
  ['Lagoon','#061d29','#073b54','#1467ce','#00d7bf','#d8f978','#f6ffdd'],
  ['Eclipse','#120e23','#302057','#7548ec','#fd5974','#ffb968','#fff2c9']
];
function faceArt(n,who='Nathan'){
 const [title,bg,mid,blue,pink,gold,cream]=colors[n];
 const clean=Array.from(who||'Nathan').slice(0,22).join('').replace(/[<>&"']/g,x=>({'<':'&lt;','>':'&gt;','&':'&amp;','"':'&quot;',"'":'&apos;'}[x]));
 const star=(x,y,s,c)=>`<path d="M0 -13Q1 -1 10 0Q1 1 0 13Q-1 1 -10 0Q-1 -1 0 -13" transform="translate(${x} ${y}) scale(${s})" fill="${c}"/>`;
 const rows=Array.from({length:24},(_,i)=>{
   let f=i/23;
   return `<path d="M-20 ${110+f*212}C${120+f*112} ${38+f*170} ${154+f*122} ${393-230*f} 480 ${300-46*f}S${814-62*f} ${30+150*f} 980 ${236-160*f}" fill="none" stroke="url(#thread)" stroke-width="${1.2+f*.86}" opacity="${.34+.63*f}"/>`
 }).join('');
 const rays=Array.from({length:63},(_,i)=>{
    const a=i*Math.PI/62,r=95+(i%3===0?25:12)+18*Math.sin(a)**3;
    return `<path d="M${480+Math.cos(a)*80} ${213-80*Math.sin(a)}L${480+Math.cos(a)*r} ${213-r*Math.sin(a)}" stroke="${gold}" opacity=".8" stroke-width="1.9"/>`
 }).join('');
 const dust=Array.from({length:136},(_,i)=>`<circle cx="${(i*701.141)%952+4}" cy="${(i*147.37)%625+21}" r="${.5+(i%5)*.33}" fill="${cream}" opacity="${.28+i%4*.1}"/>`).join('');
 const orbit=Array.from({length:10},(_,i)=>`<ellipse cx="480" cy="755" rx="${320+24*i}" ry="${143+8*i}" stroke="url(#thread)" fill="none" stroke-width="1.45" opacity=".6"/>`).join('');
 const shape='M0 0H960V690H0Z';
 const fs=Math.min(171,1390/Math.max(1,Array.from(who).length));
 const meas=document.createElement('canvas').getContext('2d');meas.font='bold 160px Arial';
 const size=Math.min(fs,838*160/Math.max(1,meas.measureText(who||'Nathan').width));
 return `<svg viewBox="0 0 960 690" preserveAspectRatio="none" width="86mm" height="54mm" xmlns="http://www.w3.org/2000/svg">
 <defs>
 <clipPath id="mask"><path d="${shape}"/></clipPath>
 <linearGradient id="thread" x1="0" x2="1"><stop stop-color="${gold}"/><stop offset=".32" stop-color="${pink}"/><stop offset=".54" stop-color="${cream}"/><stop offset=".78" stop-color="${pink}"/><stop offset="1" stop-color="${blue}"/></linearGradient>
 <radialGradient id="sky" cx="50%" cy="27%" r="67%"><stop stop-color="${pink}"/><stop offset=".28" stop-color="${blue}"/><stop offset=".68" stop-color="${mid}"/><stop offset="1" stop-color="${bg}"/></radialGradient>
 <linearGradient id="sun" x2="0" y2="1"><stop stop-color="${cream}"/><stop offset=".47" stop-color="${gold}"/><stop offset="1" stop-color="${pink}"/></linearGradient>
 <linearGradient id="night" x2="0" y2="1"><stop stop-color="${bg}" stop-opacity="0"/><stop offset=".58" stop-color="${bg}"/><stop offset="1" stop-color="${mid}"/></linearGradient>
 </defs>
 <g clip-path="url(#mask)"><rect width="960" height="690" fill="url(#sky)"/>${dust}
 ${rays}<ellipse cx="480" cy="171" rx="92" ry="106" fill="url(#sun)"/>
 <ellipse cx="480" cy="171" rx="80" ry="94" fill="${bg}"/>
 <path d="M0 194Q135 262 297 230T577 229T960 175V690H0Z" fill="${bg}" opacity=".77"/>
 ${rows}
 <rect y="207" width="960" height="490" fill="url(#night)"/>
 <g fill="url(#sun)" stroke="${bg}" stroke-width="3">
 <path id="plume" d="M476 251L441 211L364 191L332 147L409 162L295 114L255 54L410 114L445 148L452 131L476 167L452 185L475 212Z"/>
 <path d="M484 251L519 211L596 191L628 147L551 162L665 114L705 54L550 114L515 148L508 131L484 167L508 185L485 212Z"/>
 <path d="M480 99L499 151L480 188L461 151Z"/></g>
 ${star(145,122,1.35,gold)}${star(763,160,1.1,cream)}${star(611,98,.62,gold)}${star(279,136,.65,cream)}
 ${orbit}
 <path d="M62 316H298M662 316H898" stroke="${gold}" stroke-width="1.4" opacity=".66"/>
 <g fill="${cream}" text-anchor="middle" font-family="Arial, sans-serif"><text x="490" y="329" font-size="36" font-weight="700" letter-spacing="21">EDITH</text>
 <text x="480" y="${445+size*.32}" font-size="${size}" letter-spacing="-4" font-weight="700" transform="translate(0 -45) scale(1 1.1)">${clean}</text>
 <path d="M323 582H420M540 582H637" stroke="${cream}" stroke-width="1.5" opacity=".7"/>
 ${star(480,582,1.84,gold)}${star(445,582,.52,cream)}${star(515,582,.52,cream)}
 </g><path d="${shape}" stroke="url(#thread)" stroke-width="9" fill="none" opacity=".95"/>
 </g></svg>`;
}
