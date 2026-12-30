export function Badge() {
  return <div className="plate" aria-hidden="true">
    <svg viewBox="0 0 560 484" fill="none">
      <defs>
        <pattern id="grid" width="20" height="20" patternUnits="userSpaceOnUse">
          <circle cx="1" cy="1" r="1" fill="#a8a89d"/>
        </pattern>
        <pattern id="weave" width="4" height="4" patternUnits="userSpaceOnUse">
          <path d="M0 1h4" stroke="#faf8f1" opacity=".22"/>
        </pattern>
        <linearGradient id="edge" x2=".7" y2="1">
          <stop stopColor="#faf9f3"/><stop offset=".4" stopColor="#b8b8ae"/><stop offset="1" stopColor="#8b8b82"/>
        </linearGradient>
        <filter id="shade" x="-30%" y="-30%" width="180%" height="180%"><feGaussianBlur stdDeviation="12"/></filter>
      </defs>
      <path fill="url(#grid)" d="M0 0h560v484H0z"/>
      <path stroke="#86877d" d="M31 48h16m-8-8v16M513 48h16m-8-8v16M31 436h16m-8-8v16M513 436h16m-8-8v16"/>
      <g transform="rotate(-11 280 260)">
        <rect x="161" y="134" width="268" height="300" rx="38" fill="#47463a" opacity=".28" filter="url(#shade)"/>
        <rect x="139" y="111" width="282" height="307" rx="40" fill="url(#edge)" stroke="#717168"/>
        <rect x="139" y="105" width="282" height="307" rx="40" fill="#f8f6ed" stroke="#b9b9af"/>
        <rect x="229" y="119" width="102" height="14" rx="7" fill="#353832"/>
        <rect x="236" y="-90" width="88" height="219" rx="4" fill="#c63f1f"/>
        <rect x="236" y="-90" width="88" height="219" rx="4" fill="url(#weave)"/>
        <path d="M243 72h74v45h-74zM243 72l74 45m0-45-74 45" stroke="#802a0e" strokeDasharray="3 2"/>
        <rect x="160" y="149" width="240" height="237" rx="23" fill="#22241f"/>
        <circle cx="280" cy="267" r="91" stroke="#84867c" strokeWidth="9" strokeDasharray="1 4.72"/>
        <circle cx="280" cy="267" r="87" stroke="#f4f2e8" strokeWidth="14" strokeDasharray="2 43.55"/>
        <circle cx="280" cy="267" r="67" stroke="#55574e"/>
        <path d="M280 267l62-62" stroke="#ef5930" strokeWidth="4"/>
        <circle cx="280" cy="267" r="9" fill="#ef5930"/>
        <circle cx="280" cy="267" r="3" fill="#22241f"/>
        <text x="280" y="312" fontFamily="Arial,sans-serif" fontSize="11" letterSpacing="3" fill="#edeadd" textAnchor="middle">EDITH</text>
        <path d="M267 399h26" stroke="#acaca2" strokeLinecap="round" strokeWidth="3"/>
      </g>
    </svg>
  </div>;
}
