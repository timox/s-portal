import React from 'react';

const CSS = `
.pa-tabs{display:flex;align-items:center;gap:var(--space-1);border-bottom:1px solid var(--border-subtle);}
.pa-tab{
  position:relative;display:inline-flex;align-items:center;gap:var(--space-2);
  height:38px;padding:0 var(--space-3);border:0;background:transparent;cursor:pointer;
  font-family:var(--font-sans);font-size:var(--text-base);font-weight:var(--weight-medium);
  color:var(--text-muted);border-bottom:2px solid transparent;margin-bottom:-1px;
  transition:color .12s ease,border-color .12s ease;
}
.pa-tab:hover{color:var(--text-strong);}
.pa-tab:focus-visible{outline:none;box-shadow:var(--focus-ring);border-radius:var(--radius-sm);}
.pa-tab--active{color:var(--accent);border-bottom-color:var(--accent);font-weight:var(--weight-semibold);}
.pa-tab__count{font-size:var(--text-xs);font-weight:var(--weight-semibold);color:var(--text-muted);
  background:var(--neutral-wash);border-radius:var(--radius-full);padding:1px 7px;}
.pa-tab--active .pa-tab__count{background:var(--accent-wash);color:var(--accent);}
.pa-tab i,.pa-tab svg{width:16px;height:16px;}
`;

if (typeof document !== 'undefined' && !document.getElementById('pa-tabs-style')) {
  const el = document.createElement('style');
  el.id = 'pa-tabs-style';
  el.textContent = CSS;
  document.head.appendChild(el);
}

/** Underline tab bar. items=[{id,label,icon?,count?}]; controlled via active/onChange. */
export function Tabs({ items = [], active, onChange, className = '' }) {
  return (
    <div className={`pa-tabs ${className}`} role="tablist">
      {items.map(t => (
        <button
          key={t.id}
          role="tab"
          aria-selected={t.id === active}
          className={`pa-tab ${t.id === active ? 'pa-tab--active' : ''}`}
          onClick={() => onChange && onChange(t.id)}
        >
          {t.icon}
          {t.label}
          {t.count != null && <span className="pa-tab__count">{t.count}</span>}
        </button>
      ))}
    </div>
  );
}
