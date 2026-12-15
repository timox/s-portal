import React from 'react';

const CSS = `
.pa-iconbtn{
  display:inline-flex;align-items:center;justify-content:center;
  border-radius:var(--radius-md);border:1px solid transparent;background:transparent;
  color:var(--text-muted);cursor:pointer;flex:0 0 auto;
  transition:background-color .12s ease,color .12s ease,box-shadow .12s ease,border-color .12s ease;
}
.pa-iconbtn:hover:not([disabled]){background:var(--surface-hover);color:var(--text-strong);}
.pa-iconbtn:active:not([disabled]){background:var(--gray-100);}
.pa-iconbtn:focus-visible{outline:none;box-shadow:var(--focus-ring);}
.pa-iconbtn[disabled]{opacity:.45;cursor:not-allowed;}
.pa-iconbtn--sm{width:28px;height:28px;}
.pa-iconbtn--md{width:34px;height:34px;}
.pa-iconbtn--danger{color:var(--danger);}
.pa-iconbtn--danger:hover:not([disabled]){background:var(--danger-wash);color:var(--red-700);}
.pa-iconbtn--bordered{border-color:var(--border-default);background:var(--surface-card);}
.pa-iconbtn svg,.pa-iconbtn i{width:16px;height:16px;}
`;

if (typeof document !== 'undefined' && !document.getElementById('pa-iconbtn-style')) {
  const el = document.createElement('style');
  el.id = 'pa-iconbtn-style';
  el.textContent = CSS;
  document.head.appendChild(el);
}

/** Square icon-only button for table row actions (edit / delete / overflow ⋮). */
export function IconButton({
  size = 'md',
  variant = 'default',
  bordered = false,
  disabled = false,
  label,
  className = '',
  children,
  ...rest
}) {
  return (
    <button
      type="button"
      aria-label={label}
      title={label}
      disabled={disabled}
      className={`pa-iconbtn pa-iconbtn--${size} ${variant === 'danger' ? 'pa-iconbtn--danger' : ''} ${bordered ? 'pa-iconbtn--bordered' : ''} ${className}`}
      {...rest}
    >
      {children}
    </button>
  );
}
