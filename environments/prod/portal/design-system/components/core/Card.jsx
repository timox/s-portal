import React from 'react';

const CSS = `
.pa-card{
  background:var(--surface-card);border:1px solid var(--border-subtle);
  border-radius:var(--radius-lg);box-shadow:var(--shadow-sm);
  transition:box-shadow .14s ease,border-color .14s ease,transform .14s ease;
}
.pa-card--pad{padding:var(--space-4);}
.pa-card--interactive{cursor:pointer;}
.pa-card--interactive:hover{box-shadow:var(--shadow-md);border-color:var(--border-default);transform:translateY(-1px);}
.pa-card--interactive:active{transform:translateY(0);box-shadow:var(--shadow-sm);}
.pa-card--interactive:focus-visible{outline:none;box-shadow:var(--focus-ring);}
.pa-card--flat{box-shadow:none;}
`;

if (typeof document !== 'undefined' && !document.getElementById('pa-card-style')) {
  const el = document.createElement('style');
  el.id = 'pa-card-style';
  el.textContent = CSS;
  document.head.appendChild(el);
}

/** Generic white surface: app cards, service cards, summary tiles, panels. */
export function Card({
  interactive = false,
  flat = false,
  padded = true,
  as = 'div',
  className = '',
  children,
  ...rest
}) {
  const Tag = as;
  return (
    <Tag
      className={`pa-card ${padded ? 'pa-card--pad' : ''} ${interactive ? 'pa-card--interactive' : ''} ${flat ? 'pa-card--flat' : ''} ${className}`}
      {...(interactive ? { tabIndex: 0 } : {})}
      {...rest}
    >
      {children}
    </Tag>
  );
}
