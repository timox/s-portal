import React from 'react';

const CSS = `
.pa-dialog__overlay{
  position:fixed;inset:0;background:rgba(15,23,42,.55);
  display:flex;align-items:flex-start;justify-content:center;
  padding:72px var(--space-4) var(--space-4);z-index:1000;
  animation:pa-dialog-fade .12s ease;
}
@keyframes pa-dialog-fade{from{opacity:0}to{opacity:1}}
.pa-dialog{
  width:100%;max-width:480px;background:var(--surface-card);
  border-radius:var(--radius-lg);box-shadow:var(--shadow-lg);
  display:flex;flex-direction:column;max-height:calc(100vh - 96px);
  animation:pa-dialog-pop .14s cubic-bezier(.16,1,.3,1);
}
@keyframes pa-dialog-pop{from{opacity:0;transform:translateY(8px) scale(.98)}to{opacity:1;transform:none}}
.pa-dialog__head{display:flex;align-items:center;gap:var(--space-3);padding:var(--space-4) var(--space-6);border-bottom:1px solid var(--border-subtle);}
.pa-dialog__title{flex:1 1 auto;margin:0;font-size:var(--text-lg);font-weight:var(--weight-semibold);color:var(--text-strong);}
.pa-dialog__close{flex:0 0 auto;width:30px;height:30px;border:0;background:transparent;color:var(--text-muted);border-radius:var(--radius-md);cursor:pointer;display:inline-flex;align-items:center;justify-content:center;}
.pa-dialog__close:hover{background:var(--surface-hover);color:var(--text-strong);}
.pa-dialog__body{padding:var(--space-6);overflow:auto;color:var(--text-body);}
.pa-dialog__foot{display:flex;justify-content:flex-end;gap:var(--space-2);padding:var(--space-4) var(--space-6);border-top:1px solid var(--border-subtle);background:var(--surface-sunken);border-radius:0 0 var(--radius-lg) var(--radius-lg);}
`;

if (typeof document !== 'undefined' && !document.getElementById('pa-dialog-style')) {
  const el = document.createElement('style');
  el.id = 'pa-dialog-style';
  el.textContent = CSS;
  document.head.appendChild(el);
}

/** Centered modal: overlay + box with header (title + ✕), body, footer actions. */
export function Dialog({ open = true, title, onClose, footer = null, width, className = '', children }) {
  if (!open) return null;
  return (
    <div className="pa-dialog__overlay" onMouseDown={(e) => { if (e.target === e.currentTarget && onClose) onClose(); }}>
      <div className={`pa-dialog ${className}`} role="dialog" aria-modal="true" style={width ? { maxWidth: width } : undefined}>
        <div className="pa-dialog__head">
          <h2 className="pa-dialog__title">{title}</h2>
          {onClose && <button type="button" className="pa-dialog__close" aria-label="Fermer" onClick={onClose}><svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M18 6 6 18M6 6l12 12" /></svg></button>}
        </div>
        <div className="pa-dialog__body">{children}</div>
        {footer && <div className="pa-dialog__foot">{footer}</div>}
      </div>
    </div>
  );
}
