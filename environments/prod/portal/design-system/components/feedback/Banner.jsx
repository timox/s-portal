import React from 'react';

const CSS = `
.pa-banner{
  display:flex;align-items:flex-start;gap:var(--space-3);
  padding:var(--space-3) var(--space-4);border-radius:var(--radius-md);
  border:1px solid transparent;font-size:var(--text-base);line-height:var(--leading-snug);
}
.pa-banner__icon{flex:0 0 auto;margin-top:1px;display:inline-flex;}
.pa-banner__icon svg,.pa-banner__icon i{width:18px;height:18px;}
.pa-banner__body{flex:1 1 auto;color:var(--text-body);}
.pa-banner__title{font-weight:var(--weight-semibold);color:var(--text-strong);margin:0 0 2px;}
.pa-banner__close{flex:0 0 auto;border:0;background:transparent;cursor:pointer;color:var(--text-muted);padding:2px;border-radius:var(--radius-sm);display:inline-flex;}
.pa-banner__close:hover{color:var(--text-strong);background:rgba(15,23,42,.06);}

.pa-banner--info{background:var(--accent-wash);border-color:var(--blue-100);}
.pa-banner--info .pa-banner__icon{color:var(--accent);}
.pa-banner--success{background:var(--success-wash);border-color:var(--green-100);}
.pa-banner--success .pa-banner__icon{color:var(--success);}
.pa-banner--warning{background:var(--warning-wash);border-color:var(--amber-100);}
.pa-banner--warning .pa-banner__icon{color:var(--warning);}
.pa-banner--error{background:var(--danger-wash);border-color:var(--red-100);}
.pa-banner--error .pa-banner__icon{color:var(--danger);}
`;

if (typeof document !== 'undefined' && !document.getElementById('pa-banner-style')) {
  const el = document.createElement('style');
  el.id = 'pa-banner-style';
  el.textContent = CSS;
  document.head.appendChild(el);
}

const SVG = (p) => <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" {...p} />;
const ICONS = {
  info: <SVG><circle cx="12" cy="12" r="10" /><path d="M12 16v-4M12 8h.01" /></SVG>,
  success: <SVG><circle cx="12" cy="12" r="10" /><path d="m9 12 2 2 4-4" /></SVG>,
  warning: <SVG><path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3Z" /><path d="M12 9v4M12 17h.01" /></SVG>,
  error: <SVG><path d="M7.86 2h8.28L22 7.86v8.28L16.14 22H7.86L2 16.14V7.86L7.86 2z" /><path d="M12 8v4M12 16h.01" /></SVG>,
};

/** Inline alert banner: info / success / warning / error. */
export function Banner({ tone = 'info', title = null, icon = undefined, onClose = null, className = '', children }) {
  const ic = icon !== undefined ? icon : ICONS[tone];
  return (
    <div className={`pa-banner pa-banner--${tone} ${className}`} role={tone === 'error' ? 'alert' : 'status'}>
      {ic && <span className="pa-banner__icon">{ic}</span>}
      <div className="pa-banner__body">
        {title && <p className="pa-banner__title">{title}</p>}
        {children}
      </div>
      {onClose && (
        <button type="button" className="pa-banner__close" aria-label="Fermer" onClick={onClose}><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M18 6 6 18M6 6l12 12" /></svg></button>
      )}
    </div>
  );
}
