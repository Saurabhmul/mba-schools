/* Inline SVG, no icon package -- matching acharya-ai, which carries its own
 * glyph set for the same reason: an icon library is 100 kB to use eight shapes.
 *
 * `stroke="currentColor"` throughout, so an icon takes the colour of whatever
 * it sits in and no icon needs a colour prop.
 */
const base = {
  fill: 'none',
  stroke: 'currentColor',
  strokeWidth: 1.8,
  strokeLinecap: 'round',
  strokeLinejoin: 'round',
  viewBox: '0 0 24 24',
}

export function Icon({ name, className = 'h-4 w-4' }) {
  const paths = {
    home: <path d="M3 10.5 12 3l9 7.5V21H3z" />,
    labs: <path d="M4 4h16v5H4zM4 13h16v7H4z" />,
    people: (
      <>
        <circle cx="9" cy="8" r="3" />
        <path d="M3 20c0-3 2.7-5 6-5s6 2 6 5M17 11a2.5 2.5 0 1 0 0-5M21 20c0-2-1.3-3.5-3.5-4" />
      </>
    ),
    settings: (
      <>
        <circle cx="12" cy="12" r="3" />
        <path d="M12 2v3M12 19v3M4.2 4.2l2.1 2.1M17.7 17.7l2.1 2.1M2 12h3M19 12h3M4.2 19.8l2.1-2.1M17.7 6.3l2.1-2.1" />
      </>
    ),
    lock: (
      <>
        <rect x="5" y="10" width="14" height="10" rx="2" />
        <path d="M8 10V7a4 4 0 0 1 8 0v3" />
      </>
    ),
    copy: (
      <>
        <rect x="9" y="9" width="11" height="11" rx="2" />
        <path d="M5 15H4a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1h10a1 1 0 0 1 1 1v1" />
      </>
    ),
    chevron: <path d="m9 6 6 6-6 6" />,
    search: (
      <>
        <circle cx="11" cy="11" r="7" />
        <path d="m20 20-3.5-3.5" />
      </>
    ),
    chevronDown: <path d="m6 9 6 6 6-6" />,
    tick: <path d="M5 13l4 4L19 7" />,
    cross: <path d="M6 6l12 12M18 6L6 18" />,
    download: <path d="M12 3v12m0 0 4-4m-4 4-4-4M4 19h16" />,
    // Filled on purpose: a stop control reads as a solid square, not an outline.
    stop: <rect x="7" y="7" width="10" height="10" rx="2" fill="currentColor" stroke="none" />,
    signOut: <path d="M15 17l5-5-5-5M20 12H9M12 4H6a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h6" />,
    doc: (
      <>
        <path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z" />
        <path d="M14 3v5h5" />
      </>
    ),
    expand: <path d="M9 4H4v5M4 4l6 6M15 20h5v-5M20 20l-6-6" />,
    shrink: <path d="M4 9h5V4M4 4l5 5M20 15h-5v5M20 20l-5-5" />,
  }
  return (
    <svg {...base} className={className} aria-hidden="true">
      {paths[name] || paths.doc}
    </svg>
  )
}
