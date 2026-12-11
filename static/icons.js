// Resource pictures drawn on each tile. Coordinates are in "tile units":
// a tile is about 1.7 wide, and these sit in a box roughly 0.7 wide.
// Filled shapes use the theme's --glyph color; lines use stroke="currentColor".
// Swap any of these for your own SVG art.

window.GLYPHS = {
  wood: `
    <path d="M-0.17,-0.30 L-0.33,0.06 L-0.01,0.06 Z"/>
    <path d="M0.14,-0.38 L-0.05,0.10 L0.33,0.10 Z"/>
    <rect x="-0.20" y="0.05" width="0.06" height="0.10"/>
    <rect x="0.11" y="0.09" width="0.06" height="0.10"/>`,

  brick: `
    <rect x="-0.31" y="0.02" width="0.29" height="0.13" rx="0.02"/>
    <rect x="0.02" y="0.02" width="0.29" height="0.13" rx="0.02"/>
    <rect x="-0.145" y="-0.15" width="0.29" height="0.13" rx="0.02"/>`,

  sheep: `
    <circle cx="-0.06" cy="-0.04" r="0.13"/>
    <circle cx="0.10" cy="-0.07" r="0.13"/>
    <circle cx="0.18" cy="0.03" r="0.10"/>
    <circle cx="0.00" cy="0.05" r="0.11"/>
    <ellipse cx="-0.25" cy="-0.06" rx="0.08" ry="0.065"/>
    <path d="M-0.06,0.12 V0.22 M0.12,0.10 V0.22" fill="none" stroke="currentColor" stroke-width="0.045" stroke-linecap="round"/>`,

  wheat: `
    <path d="M0,0.26 V-0.30" fill="none" stroke="currentColor" stroke-width="0.04" stroke-linecap="round"/>
    <ellipse cx="-0.07" cy="-0.20" rx="0.05" ry="0.09" transform="rotate(-30 -0.07 -0.20)"/>
    <ellipse cx="0.07" cy="-0.20" rx="0.05" ry="0.09" transform="rotate(30 0.07 -0.20)"/>
    <ellipse cx="-0.07" cy="-0.06" rx="0.05" ry="0.09" transform="rotate(-30 -0.07 -0.06)"/>
    <ellipse cx="0.07" cy="-0.06" rx="0.05" ry="0.09" transform="rotate(30 0.07 -0.06)"/>
    <ellipse cx="-0.07" cy="0.08" rx="0.05" ry="0.09" transform="rotate(-30 -0.07 0.08)"/>
    <ellipse cx="0.07" cy="0.08" rx="0.05" ry="0.09" transform="rotate(30 0.07 0.08)"/>
    <ellipse cx="0" cy="-0.33" rx="0.045" ry="0.08"/>`,

  ore: `
    <path d="M-0.36,0.14 L-0.12,-0.24 L0.02,-0.03 L0.13,-0.17 L0.36,0.14 Z"/>`,

  desert: `
    <circle cx="0.16" cy="-0.16" r="0.09"/>
    <path d="M-0.36,0.08 Q-0.18,-0.06 0,0.08 T0.36,0.08 M-0.24,0.20 Q-0.08,0.10 0.08,0.20 T0.32,0.20"
      fill="none" stroke="currentColor" stroke-width="0.045" stroke-linecap="round"/>`,
};
