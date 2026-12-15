import React from 'react';

const CSS = `
.pa-check{display:inline-flex;align-items:flex-start;gap:var(--space-2);cursor:pointer;font-size:var(--text-base);color:var(--text-body);user-select:none;}
.pa-check input{position:absolute;opacity:0;width:0;height:0;}
.pa-check__box{
  width:18px;height:18px;flex:0 0 auto;margin-top:1px;box-sizing:border-box;
  border:1px solid var(--border-strong);border-radius:var(--radius-sm);background:var(--surface-card);
  display:inline-flex;align-items:center;justify-content:center;color:#fff;
  transition:background-color .12s ease,border-color .12s ease,box-shadow .12s ease;
}
.pa-check__box svg{width:12px;height:12px;opacity:0;transform:scale(.6);transition:opacity .1s ease,transform .1s ease;}
.pa-check input:checked + .pa-check__box{background:var(--accent);border-color:var(--accent);}
.pa-check input:checked + .pa-check__box svg{opacity:1;transform:scale(1);}
.pa-check input:focus-visible + .pa-check__box{box-shadow:var(--focus-ring);}
.pa-check input:disabled + .pa-check__box{background:var(--surface-sunken);border-color:var(--border-default);}
.pa-check--disabled{opacity:.55;cursor:not-allowed;}
`;

if (typeof document !== 'undefined' && !document.getElementById('pa-check-style')) {
  const el = document.createElement('style');
  el.id = 'pa-check-style';
  el.textContent = CSS;
  document.head.appendChild(el);
}

/** Checkbox with label. Controlled via checked/onChange like a native input. */
export function Checkbox({ label, disabled = false, className = '', ...rest }) {
  return (
    <label className={`pa-check ${disabled ? 'pa-check--disabled' : ''} ${className}`}>
      <input type="checkbox" disabled={disabled} {...rest} />
      <span className="pa-check__box">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="3.5" strokeLinecap="round" strokeLinejoin="round"><polyline points="20 6 9 17 4 12" /></svg>
      </span>
      {label != null && <span>{label}</span>}
    </label>
  );
}
