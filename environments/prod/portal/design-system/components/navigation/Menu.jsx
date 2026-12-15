import React from 'react';
import ReactDOM from 'react-dom';

const CSS = `
.pa-menu{position:relative;display:inline-flex;}
.pa-menu__pop{
  position:fixed;z-index:1000;min-width:180px;
  background:var(--surface-card);border:1px solid var(--border-subtle);
  border-radius:var(--radius-md);box-shadow:var(--shadow-lg);padding:var(--space-1);
  animation:pa-menu-pop .1s ease;
}
@keyframes pa-menu-pop{from{opacity:0;transform:translateY(-4px)}to{opacity:1;transform:none}}
.pa-menu__item{
  display:flex;align-items:center;gap:var(--space-2);width:100%;box-sizing:border-box;
  padding:7px var(--space-3);border:0;background:transparent;cursor:pointer;text-align:left;
  font-family:var(--font-sans);font-size:var(--text-sm);color:var(--text-body);border-radius:var(--radius-sm);
}
.pa-menu__item:hover{background:var(--surface-hover);color:var(--text-strong);}
.pa-menu__item--danger{color:var(--danger-text);}
.pa-menu__item--danger:hover{background:var(--danger-wash);}
.pa-menu__item i,.pa-menu__item svg{width:15px;height:15px;color:var(--text-muted);}
.pa-menu__item--danger i{color:var(--danger);}
.pa-menu__sep{height:1px;background:var(--border-subtle);margin:var(--space-1) 0;}
`;

if (typeof document !== 'undefined' && !document.getElementById('pa-menu-style')) {
  const el = document.createElement('style');
  el.id = 'pa-menu-style';
  el.textContent = CSS;
  document.head.appendChild(el);
}

/** Overflow (⋮) dropdown menu. items=[{label,icon?,danger?,onClick}] or {separator:true}.
 * Le panneau est porté dans document.body (position:fixed calculée depuis le
 * déclencheur) : un ancestor avec overflow:hidden (carte, table arrondie) ne
 * le decoupe plus — c'etait le cas dans les vues admin en table (ex: Anomalies
 * signalees), ou le menu disparaissait sous la bordure de la carte. */
export function Menu({ trigger, items = [], align = 'right', className = '' }) {
  const [open, setOpen] = React.useState(false);
  const [pos, setPos] = React.useState(null);
  const ref = React.useRef(null);
  const popRef = React.useRef(null);   // panneau porté hors de `ref` (document.body)

  const place = () => {
    const el = ref.current;
    if (!el) return;
    const r = el.getBoundingClientRect();
    setPos(align === 'left'
      ? { top: r.bottom + 4, left: r.left }
      : { top: r.bottom + 4, right: Math.max(0, window.innerWidth - r.right) });
  };

  React.useEffect(() => {
    if (!open) return;
    place();
    // Le panneau est porte dans document.body : ref.current (le declencheur)
    // ne le contient plus dans le DOM. Sans popRef, tout mousedown DANS le
    // menu est vu comme "dehors" et referme avant que le clic n'aboutisse
    // (le menu semblait disparaitre pile au moment de cliquer un item).
    const onDoc = (e) => {
      if (ref.current && ref.current.contains(e.target)) return;
      if (popRef.current && popRef.current.contains(e.target)) return;
      setOpen(false);
    };
    const onEscape = (e) => { if (e.key === 'Escape') setOpen(false); };
    const onClose = () => setOpen(false);
    document.addEventListener('mousedown', onDoc);
    document.addEventListener('keydown', onEscape);
    // Repositionner suivrait un scroll/resize ; plus simple et sans surprise
    // de refermer le menu (comportement standard des menus flottants).
    window.addEventListener('scroll', onClose, true);
    window.addEventListener('resize', onClose);
    return () => {
      document.removeEventListener('mousedown', onDoc);
      document.removeEventListener('keydown', onEscape);
      window.removeEventListener('scroll', onClose, true);
      window.removeEventListener('resize', onClose);
    };
  }, [open]);

  return (
    <span className={`pa-menu ${className}`} ref={ref}>
      <span onClick={() => setOpen(v => !v)}>{trigger}</span>
      {open && pos && ReactDOM.createPortal(
        <div className="pa-menu__pop" style={pos} role="menu" ref={popRef}>
          {items.map((it, i) => it.separator
            ? <div key={i} className="pa-menu__sep" />
            : (
              <button key={i} role="menuitem" className={`pa-menu__item ${it.danger ? 'pa-menu__item--danger' : ''}`}
                onClick={() => { setOpen(false); it.onClick && it.onClick(); }}>
                {it.icon}{it.label}
              </button>
            ))}
        </div>,
        document.body
      )}
    </span>
  );
}
