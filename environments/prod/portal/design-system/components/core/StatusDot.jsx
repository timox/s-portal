import React from 'react';

const CSS = `
.pa-statusdot{display:inline-flex;align-items:center;gap:var(--space-2);font-size:var(--text-sm);color:var(--text-body);}
.pa-statusdot__dot{width:8px;height:8px;border-radius:var(--radius-full);flex:0 0 auto;position:relative;}
.pa-statusdot__dot--lg{width:10px;height:10px;}
.pa-statusdot--success .pa-statusdot__dot{background:var(--success);}
.pa-statusdot--danger  .pa-statusdot__dot{background:var(--danger);}
.pa-statusdot--warning .pa-statusdot__dot{background:var(--warning);}
.pa-statusdot--neutral .pa-statusdot__dot{background:var(--gray-400);}
.pa-statusdot--accent  .pa-statusdot__dot{background:var(--accent);}
/* soft ring for emphasis */
.pa-statusdot--ring .pa-statusdot__dot::after{content:"";position:absolute;inset:-3px;border-radius:var(--radius-full);background:currentColor;opacity:.18;}
.pa-statusdot--success.pa-statusdot--ring .pa-statusdot__dot{color:var(--success);}
.pa-statusdot--danger.pa-statusdot--ring  .pa-statusdot__dot{color:var(--danger);}
.pa-statusdot--warning.pa-statusdot--ring .pa-statusdot__dot{color:var(--warning);}
`;

if (typeof document !== 'undefined' && !document.getElementById('pa-statusdot-style')) {
  const el = document.createElement('style');
  el.id = 'pa-statusdot-style';
  el.textContent = CSS;
  document.head.appendChild(el);
}

/** Small colored status dot, optionally labelled. valid=green / expired=red / absent=gray. */
export function StatusDot({
  status = 'neutral',
  size = 'sm',
  ring = false,
  label = null,
  className = '',
  ...rest
}) {
  return (
    <span className={`pa-statusdot pa-statusdot--${status} ${ring ? 'pa-statusdot--ring' : ''} ${className}`} {...rest}>
      <span className={`pa-statusdot__dot ${size === 'lg' ? 'pa-statusdot__dot--lg' : ''}`} />
      {label != null && <span>{label}</span>}
    </span>
  );
}
