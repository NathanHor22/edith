// A fixed set of filaments. Only the inner bars pulse, and only while the
// server is transcribing. This graphic never accesses a microphone.
function filament(layer: number) {
  const phase = layer * Math.PI;
  const points = Array.from({ length: 144 }, (_, index) => {
    const a = index * Math.PI / 72;
    const r = 99 + 7 * Math.cos(3 * a + phase) + 12 * Math.sin(2 * a - phase)
      + 8 * Math.sin(5 * a - 2 * phase) + 5 * layer;
    return (r * Math.cos(a)).toFixed(1) + "," + (r * Math.sin(a)).toFixed(1);
  });
  return "M" + points.join(" ") + "Z";
}

const strand = <g id="strands" fill="none" stroke="url(#ribbon)">
  {Array.from({ length: 30 }, (_, i) => {
    const y = i - 14;
    return <path key={i} opacity={i % 6 ? .34 : .76} strokeWidth={i % 6 ? .6 : 1}
      d={`M-620 ${y * .4} C-495 ${-y * 1.7} -432 ${-30 + y} -363 -6
        S-270 ${52 + y * 2.1} -208 ${y * 1.5} S-158 ${-24 - y * 1.7} -82 ${y * .55}`} />;
  })}
</g>;

export const voiceMark = <svg className="voice-mark" aria-hidden="true" viewBox="-600 -150 1200 300">
  <defs>
    <linearGradient id="ribbon" gradientUnits="userSpaceOnUse" x1="-590" x2="-84" y1="0" y2="0">
      <stop stopColor="#4655ec" stopOpacity="0" /><stop offset=".5" stopColor="#6877ff" stopOpacity=".67" />
      <stop offset=".89" stopColor="#44ddff" stopOpacity=".95" /><stop offset="1" stopColor="#6afff4" stopOpacity="0" />
    </linearGradient>
    <linearGradient id="ion" x1=".1" y1=".12" x2=".85" y2=".92">
      <stop stopColor="#b6fcff" /><stop offset=".3" stopColor="#42e9ff" />
      <stop offset=".62" stopColor="#3580ff" /><stop offset=".94" stopColor="#b990ff" />
    </linearGradient>
    <radialGradient id="halo">
      <stop stopColor="#062539" stopOpacity=".33" /><stop offset=".5" stopColor="#0b2462" stopOpacity=".4" />
      <stop offset=".68" stopColor="#2594ff" stopOpacity=".21" /><stop offset="1" stopColor="#1550fc" stopOpacity="0" />
    </radialGradient>
  </defs>
  {strand}
  <use href="#strands" transform="rotate(180)" />
  <circle r="148" fill="url(#halo)" />
  <g fill="none" stroke="url(#ion)">
    <circle r="138" pathLength="180" strokeDasharray=".27 .73" strokeWidth="2.8" opacity=".6" />
    <circle r="138" pathLength="100" strokeDasharray="4 21" strokeDashoffset="2" strokeWidth="2.5" />
    {Array.from({ length: 32 }, (_, i) => <path key={i} d={filament(i / 31)}
      strokeWidth={i % 8 ? .8 : 1.4} opacity={i % 8 ? .42 : .95} />)}
    <circle r="69" strokeWidth=".65" opacity=".55" />
  </g>
  <g stroke="#dcffff" strokeWidth="6" strokeLinecap="round">
    {[5, 16, 27, 12, 21, 10, 4].map((h, i) =>
      <path key={i} d={`M${(i - 3) * 10} ${-h}v${h * 2}`} />)}
  </g>
</svg>;
