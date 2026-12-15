import React from 'react';

const CSS = `
.pa-input{
  width:100%;height:var(--control-md);box-sizing:border-box;
  font-family:var(--font-sans);font-size:var(--text-base);color:var(--text-strong);
  background:var(--surface-card);border:1px solid var(--border-default);
  border-radius:var(--radius-md);padding:0 var(--space-3);
  transition:border-color .12s ease,box-shadow .12s ease;
}
.pa-input::placeholder{color:var(--text-faint);}
.pa-input:hover:not(:disabled):not(:focus){border-color:var(--border-strong);}
.pa-input:focus{outline:none;border-color:var(--accent);box-shadow:var(--focus-ring);}
.pa-input:disabled{background:var(--surface-sunken);color:var(--text-muted);cursor:not-allowed;}
.pa-input--mono{font-family:var(--font-mono);}
.pa-input--invalid{border-color:var(--danger);}
.pa-input--invalid:focus{box-shadow:0 0 0 3px rgba(220,38,38,.30);}

.pa-inputwrap{position:relative;display:flex;align-items:center;}
.pa-inputwrap .pa-input{padding-right:38px;}
.pa-inputwrap__icon{position:absolute;right:6px;display:inline-flex;align-items:center;justify-content:center;
  width:28px;height:28px;border:0;background:transparent;color:var(--text-muted);cursor:pointer;border-radius:var(--radius-sm);}
.pa-inputwrap__icon:hover{color:var(--text-strong);background:var(--surface-hover);}
.pa-inputwrap__lead{position:absolute;left:10px;color:var(--text-faint);display:inline-flex;pointer-events:none;}
.pa-inputwrap__lead ~ .pa-input{padding-left:32px;}
`;

if (typeof document !== 'undefined' && !document.getElementById('pa-input-style')) {
  const el = document.createElement('style');
  el.id = 'pa-input-style';
  el.textContent = CSS;
  document.head.appendChild(el);
}

/** Text / password / search input. Pass leadingIcon for search; password adds a reveal toggle. */
export function Input({
  type = 'text',
  mono = false,
  invalid = false,
  leadingIcon = null,
  className = '',
  ...rest
}) {
  const [reveal, setReveal] = React.useState(false);
  const isPassword = type === 'password';
  const effType = isPassword && reveal ? 'text' : type;
  const input = (
    <input
      type={effType}
      className={`pa-input ${mono ? 'pa-input--mono' : ''} ${invalid ? 'pa-input--invalid' : ''} ${className}`}
      {...rest}
    />
  );
  if (!isPassword && !leadingIcon) return input;
  return (
    <span className="pa-inputwrap">
      {leadingIcon && <span className="pa-inputwrap__lead">{leadingIcon}</span>}
      {input}
      {isPassword && (
        <button type="button" className="pa-inputwrap__icon" aria-label={reveal ? 'Masquer' : 'Afficher'} onClick={() => setReveal(v => !v)}>
          {reveal
            ? <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M9.88 9.88a3 3 0 1 0 4.24 4.24" /><path d="M10.73 5.08A10.43 10.43 0 0 1 12 5c7 0 10 7 10 7a13.16 13.16 0 0 1-1.67 2.68" /><path d="M6.61 6.61A13.526 13.526 0 0 0 2 12s3 7 10 7a9.74 9.74 0 0 0 5.39-1.61" /><line x1="2" x2="22" y1="2" y2="22" /></svg>
            : <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M2 12s3-7 10-7 10 7 10 7-3 7-10 7-10-7-10-7Z" /><circle cx="12" cy="12" r="3" /></svg>}
        </button>
      )}
    </span>
  );
}
