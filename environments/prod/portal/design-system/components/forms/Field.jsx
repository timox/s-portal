import React from 'react';

const CSS = `
.pa-field{display:flex;flex-direction:column;gap:var(--space-2);}
.pa-field__label{font-size:var(--text-sm);font-weight:var(--weight-semibold);color:var(--text-strong);display:flex;align-items:center;gap:6px;}
.pa-field__req{color:var(--danger);font-weight:var(--weight-bold);}
.pa-field__hint{font-size:var(--text-xs);color:var(--text-muted);line-height:var(--leading-snug);}
.pa-field__hint--error{color:var(--danger-text);}
`;

if (typeof document !== 'undefined' && !document.getElementById('pa-field-style')) {
  const el = document.createElement('style');
  el.id = 'pa-field-style';
  el.textContent = CSS;
  document.head.appendChild(el);
}

/** Form field wrapper: label (+ optional required mark) above control, help text below. */
export function Field({ label, htmlFor, required = false, hint = null, error = null, className = '', children }) {
  return (
    <div className={`pa-field ${className}`}>
      {label && (
        <label className="pa-field__label" htmlFor={htmlFor}>
          {label}{required && <span className="pa-field__req">*</span>}
        </label>
      )}
      {children}
      {(error || hint) && (
        <span className={`pa-field__hint ${error ? 'pa-field__hint--error' : ''}`}>{error || hint}</span>
      )}
    </div>
  );
}
