/** Three head-and-shoulders figures standing together: faded artwork for the Groups banner. Uses currentColor. */
export function PeopleArt({ className = '' }: { className?: string }) {
  return (
    <svg viewBox="0 0 150 100" className={className} aria-hidden="true" fill="currentColor">
      {/* left */}
      <circle cx="30" cy="42" r="13" fillOpacity="0.65" />
      <path d="M6 100c0-20 10-33 24-33s24 13 24 33z" fillOpacity="0.65" />
      {/* right */}
      <circle cx="120" cy="42" r="13" fillOpacity="0.65" />
      <path d="M96 100c0-20 10-33 24-33s24 13 24 33z" fillOpacity="0.65" />
      {/* middle, in front */}
      <circle cx="75" cy="32" r="16" />
      <path d="M45 100c0-26 13-43 30-43s30 17 30 43z" />
    </svg>
  )
}
