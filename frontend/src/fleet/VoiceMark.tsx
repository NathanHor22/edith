// Ink on the invitation. The five pen marks move only during actual capture,
// upload or transcription. The browser never requests microphone access.
export const voiceMark = <svg className="voice-mark" aria-hidden="true" viewBox="0 0 158 100"
  fill="none" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round" strokeWidth="3.4">
  <path fill="#a5e2d7" stroke="none" d="M68 19 Q124 20 127 45T101 76L107 89 84 78 61 79Z"/>
  <path d="M84 21Q132 19 131 51Q130 70 106 76L111 89 86 79Q71 82 57 75"/>
  <path fill="#fffaf0" d="M31 43C28 8 85 3 104 26S95 71 63 70L40 83 44 66Q30 59 31 43Z"/>
  <path strokeWidth="1.5" d="M38 27Q55 5 90 16M43 67Q28 58 34 36M91 66Q123 50 105 29"/>
  <path d="M20 39 9 36m15-6L11 19m22 3L27 10M136 65l11 4m-14 3 6 9"/>
  <g strokeWidth="4.6" stroke="#13695f">
    {[5, 13, 19, 11, 6].map((h, i) => <path key={i} d={"M" + (48 + i * 10) + " " + (42 - h) + "v" + h * 2} />)}
  </g>
</svg>;
