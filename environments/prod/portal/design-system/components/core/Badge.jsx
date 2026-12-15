import React from 'react';

const CSS = `
.pa-badge{
  display:inline-flex;align-items:center;gap:5px;
  font-family:var(--font-sans);font-weight:var(--weight-semibold);
  font-size:var(--text-xs);line-height:1;white-space:nowrap;
  padding:3px 8px;border-radius:var(--radius-sm);border:1px solid transparent;
}
.pa-badge--pill{border-radius:var(--radius-full);}
.pa-badge--mono{font-family:var(--font-mono);font-weight:var(--weight-medium);letter-spacing:-0.01em;}

/* tones */
.pa-badge--neutral{background:var(--neutral-wash);color:var(--neutral-text);border-color:var(--border-subtle);}
.pa-badge--accent{background:var(--accent-wash);color:var(--accent);border-color:var(--blue-100);}
.pa-badge--success{background:var(--success-wash);color:var(--success-text);border-color:var(--green-100);}
.pa-badge--danger{background:var(--danger-wash);color:var(--danger-text);border-color:var(--red-100);}
.pa-badge--warning{background:var(--warning-wash);color:var(--warning-text);border-color:var(--amber-100);}

/* solid (filled) tone for protocols / emphasis */
.pa-badge--solid.pa-badge--neutral{background:var(--gray-600);color:#fff;border-color:transparent;}
.pa-badge--solid.pa-badge--accent{background:var(--accent);color:#fff;border-color:transparent;}
.pa-badge--solid.pa-badge--success{background:var(--success);color:#fff;border-color:transparent;}
.pa-badge--solid.pa-badge--danger{background:var(--danger);color:#fff;border-color:transparent;}
.pa-badge--solid.pa-badge--warning{background:var(--warning);color:#fff;border-color:transparent;}

.pa-badge svg,.pa-badge i{width:12px;height:12px;}
`;

if (typeof document !== 'undefined' && !document.getElementById('pa-badge-style')) {
  const el = document.createElement('style');
  el.id = 'pa-badge-style';
  el.textContent = CSS;
  document.head.appendChild(el);
}

/**
 * Unified colored badge for status, protocol, type and meta labels.
 * One system, five tones, two fills — never invent a new badge style.
 */
export function Badge({
  tone = 'neutral',
  solid = false,
  pill = false,
  mono = false,
  icon = null,
  className = '',
  children,
  ...rest
}) {
  return (
    <span
      className={`pa-badge pa-badge--${tone} ${solid ? 'pa-badge--solid' : ''} ${pill ? 'pa-badge--pill' : ''} ${mono ? 'pa-badge--mono' : ''} ${className}`}
      {...rest}
    >
      {icon}
      {children}
    </span>
  );
}
