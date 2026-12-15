import React from 'react';

const CSS = `
.pa-selectwrap{position:relative;display:inline-flex;width:100%;}
.pa-select{
  width:100%;height:var(--control-md);box-sizing:border-box;appearance:none;
  font-family:var(--font-sans);font-size:var(--text-base);color:var(--text-strong);
  background:var(--surface-card);border:1px solid var(--border-default);
  border-radius:var(--radius-md);padding:0 32px 0 var(--space-3);cursor:pointer;
  transition:border-color .12s ease,box-shadow .12s ease;
}
.pa-select:hover:not(:disabled):not(:focus){border-color:var(--border-strong);}
.pa-select:focus{outline:none;border-color:var(--accent);box-shadow:var(--focus-ring);}
.pa-select:disabled{background:var(--surface-sunken);color:var(--text-muted);cursor:not-allowed;}
.pa-selectwrap__chev{position:absolute;right:10px;top:50%;transform:translateY(-50%);pointer-events:none;color:var(--text-muted);display:inline-flex;}
.pa-selectwrap__chev svg,.pa-selectwrap__chev i{width:16px;height:16px;}
`;

if (typeof document !== 'undefined' && !document.getElementById('pa-select-style')) {
  const el = document.createElement('style');
  el.id = 'pa-select-style';
  el.textContent = CSS;
  document.head.appendChild(el);
}

/** Native select with custom chevron. Pass options=[{value,label}] or children <option>. */
export function Select({ options = null, invalid = false, className = '', children, ...rest }) {
  return (
    <span className="pa-selectwrap">
      <select className={`pa-select ${className}`} style={invalid ? { borderColor: 'var(--danger)' } : undefined} {...rest}>
        {options
          ? options.map(o => <option key={o.value} value={o.value}>{o.label}</option>)
          : children}
      </select>
      <span className="pa-selectwrap__chev"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="m6 9 6 6 6-6" /></svg></span>
    </span>
  );
}
