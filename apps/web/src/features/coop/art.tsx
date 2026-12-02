/** A safe box with flowers growing at its feet: faded artwork for the Cooperative banner. Uses currentColor, so the banner decides the tint. */
export function SafeArt({ className = '' }: { className?: string }) {
  return (
    <svg viewBox="0 0 130 110" className={className} aria-hidden="true" fill="none" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round">
      {/* the safe */}
      <rect x="34" y="14" width="68" height="62" rx="8" strokeWidth="4" fill="currentColor" fillOpacity="0.28" />
      <rect x="42" y="22" width="52" height="46" rx="5" strokeWidth="2.5" />
      <circle cx="68" cy="45" r="13" strokeWidth="3" />
      <circle cx="68" cy="45" r="3.5" fill="currentColor" />
      <path d="M68 32v5M68 53v5M55 45h5M76 45h5" strokeWidth="2.5" />
      <path d="M44 76v8M92 76v8" strokeWidth="5" />
      <path d="M97 36v18" strokeWidth="5" />
      {/* flowers at the foot */}
      <path d="M18 104c0-10 1-18 5-26" strokeWidth="3" />
      <g fill="currentColor" fillOpacity="0.55" strokeWidth="2">
        <circle cx="23" cy="70" r="4" /><circle cx="29" cy="75" r="4" /><circle cx="17" cy="75" r="4" /><circle cx="23" cy="80" r="4" />
      </g>
      <circle cx="23" cy="75" r="3" fill="currentColor" stroke="none" />
      <path d="M112 104c0-8-1-15-4-21" strokeWidth="3" />
      <g fill="currentColor" fillOpacity="0.55" strokeWidth="2">
        <circle cx="108" cy="76" r="3.5" /><circle cx="113" cy="80" r="3.5" /><circle cx="103" cy="80" r="3.5" /><circle cx="108" cy="84" r="3.5" />
      </g>
      <circle cx="108" cy="80" r="2.5" fill="currentColor" stroke="none" />
      <path d="M30 104c4-6 8-8 14-8M104 104c-4-5-8-7-12-7M8 104h114" strokeWidth="3" />
    </svg>
  )
}
