import React from 'react';

const CSS = `
.pa-btn{
  display:inline-flex;align-items:center;justify-content:center;gap:var(--space-2);
  font-family:var(--font-sans);font-weight:var(--weight-semibold);
  border-radius:var(--radius-md);border:1px solid transparent;
  cursor:pointer;white-space:nowrap;user-select:none;
  transition:background-color .12s ease,border-color .12s ease,box-shadow .12s ease,color .12s ease;
}
.pa-btn:focus-visible{outline:none;box-shadow:var(--focus-ring);}
.pa-btn[disabled]{cursor:not-allowed;opacity:.5;box-shadow:none;}

/* sizes */
.pa-btn--md{height:var(--control-md);padding:0 var(--space-4);font-size:var(--text-base);}
.pa-btn--sm{height:var(--control-sm);padding:0 var(--space-3);font-size:var(--text-sm);}

/* primary */
.pa-btn--primary{background:var(--accent);color:var(--text-on-accent);}
.pa-btn--primary:hover:not([disabled]){background:var(--accent-hover);}
.pa-btn--primary:active:not([disabled]){background:var(--accent-active);}

/* secondary (outline) */
.pa-btn--secondary{background:var(--surface-card);color:var(--text-body);border-color:var(--border-default);box-shadow:var(--shadow-xs);}
.pa-btn--secondary:hover:not([disabled]){background:var(--surface-hover);border-color:var(--border-strong);color:var(--text-strong);}
.pa-btn--secondary:active:not([disabled]){background:var(--gray-100);}

/* danger */
.pa-btn--danger{background:var(--danger);color:#fff;}
.pa-btn--danger:hover:not([disabled]){background:var(--red-700);}

/* ghost */
.pa-btn--ghost{background:transparent;color:var(--text-body);}
.pa-btn--ghost:hover:not([disabled]){background:var(--surface-hover);color:var(--text-strong);}

/* link */
.pa-btn--link{background:transparent;color:var(--text-link);padding:0;height:auto;border:0;font-weight:var(--weight-medium);}
.pa-btn--link:hover:not([disabled]){text-decoration:underline;}
.pa-btn--link:focus-visible{box-shadow:none;text-decoration:underline;}

.pa-btn svg{width:1em;height:1em;flex:0 0 auto;}
`;

if (typeof document !== 'undefined' && !document.getElementById('pa-btn-style')) {
  const el = document.createElement('style');
  el.id = 'pa-btn-style';
  el.textContent = CSS;
  document.head.appendChild(el);
}

/**
 * Primary action button. Single blue for primary; outline for secondary;
 * red only for destructive intent.
 */
export function Button({
  variant = 'primary',
  size = 'md',
  icon = null,
  iconRight = null,
  disabled = false,
  type = 'button',
  className = '',
  children,
  ...rest
}) {
  return (
    <button
      type={type}
      disabled={disabled}
      className={`pa-btn pa-btn--${variant} pa-btn--${size} ${className}`}
      {...rest}
    >
      {icon}
      {children != null && <span>{children}</span>}
      {iconRight}
    </button>
  );
}
