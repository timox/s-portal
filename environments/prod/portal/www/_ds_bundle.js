/* Portal Admin Design System — bundle NETTOYE (13 composants DS uniquement). Origine contaminee retiree (ecrans dupliques, window.PORTAL, appli audio d un autre projet). Sources: design-system/ ; cf design-system/REGEN.md. */

(() => {

const __ds_ns = (window.PortalAdminDesignSystem_d1545d = window.PortalAdminDesignSystem_d1545d || {});

const __ds_scope = {};

(__ds_ns.__errors = __ds_ns.__errors || []);

// components/core/Badge.jsx
try { (() => {
function _extends() { return _extends = Object.assign ? Object.assign.bind() : function (n) { for (var e = 1; e < arguments.length; e++) { var t = arguments[e]; for (var r in t) ({}).hasOwnProperty.call(t, r) && (n[r] = t[r]); } return n; }, _extends.apply(null, arguments); }
const CSS = `
.pa-badge{
  display:inline-flex;align-items:center;gap:5px;
  font-family:var(--font-sans);font-weight:var(--weight-semibold);
  font-size:var(--text-xs);line-height:1;white-space:nowrap;
  padding:3px 8px;border-radius:var(--radius-sm);border:1px solid transparent;
}
.pa-badge--pill{border-radius:var(--radius-full);}
.pa-badge--mono{font-family:var(--font-mono);font-weight:var(--weight-medium);letter-spacing:-0.01em;}

/* tones */
.pa-badge--neutral{background:var(--neutral-wash);color:var(--neutral-text);border-color:var(--border-subtle);}
.pa-badge--accent{background:var(--accent-wash);color:var(--accent);border-color:var(--blue-100);}
.pa-badge--success{background:var(--success-wash);color:var(--success-text);border-color:var(--green-100);}
.pa-badge--danger{background:var(--danger-wash);color:var(--danger-text);border-color:var(--red-100);}
.pa-badge--warning{background:var(--warning-wash);color:var(--warning-text);border-color:var(--amber-100);}

/* solid (filled) tone for protocols / emphasis */
.pa-badge--solid.pa-badge--neutral{background:var(--gray-600);color:#fff;border-color:transparent;}
.pa-badge--solid.pa-badge--accent{background:var(--accent);color:#fff;border-color:transparent;}
.pa-badge--solid.pa-badge--success{background:var(--success);color:#fff;border-color:transparent;}
.pa-badge--solid.pa-badge--danger{background:var(--danger);color:#fff;border-color:transparent;}
.pa-badge--solid.pa-badge--warning{background:var(--warning);color:#fff;border-color:transparent;}

.pa-badge svg,.pa-badge i{width:12px;height:12px;}
`;
if (typeof document !== 'undefined' && !document.getElementById('pa-badge-style')) {
  const el = document.createElement('style');
  el.id = 'pa-badge-style';
  el.textContent = CSS;
  document.head.appendChild(el);
}

/**
 * Unified colored badge for status, protocol, type and meta labels.
 * One system, five tones, two fills — never invent a new badge style.
 */
function Badge({
  tone = 'neutral',
  solid = false,
  pill = false,
  mono = false,
  icon = null,
  className = '',
  children,
  ...rest
}) {
  return /*#__PURE__*/React.createElement("span", _extends({
    className: `pa-badge pa-badge--${tone} ${solid ? 'pa-badge--solid' : ''} ${pill ? 'pa-badge--pill' : ''} ${mono ? 'pa-badge--mono' : ''} ${className}`
  }, rest), icon, children);
}
Object.assign(__ds_scope, { Badge });
})(); } catch (e) { __ds_ns.__errors.push({ path: "components/core/Badge.jsx", error: String((e && e.message) || e) }); }

// components/core/Button.jsx
try { (() => {
function _extends() { return _extends = Object.assign ? Object.assign.bind() : function (n) { for (var e = 1; e < arguments.length; e++) { var t = arguments[e]; for (var r in t) ({}).hasOwnProperty.call(t, r) && (n[r] = t[r]); } return n; }, _extends.apply(null, arguments); }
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
function Button({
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
  return /*#__PURE__*/React.createElement("button", _extends({
    type: type,
    disabled: disabled,
    className: `pa-btn pa-btn--${variant} pa-btn--${size} ${className}`
  }, rest), icon, children != null && /*#__PURE__*/React.createElement("span", null, children), iconRight);
}
Object.assign(__ds_scope, { Button });
})(); } catch (e) { __ds_ns.__errors.push({ path: "components/core/Button.jsx", error: String((e && e.message) || e) }); }

// components/core/Card.jsx
try { (() => {
function _extends() { return _extends = Object.assign ? Object.assign.bind() : function (n) { for (var e = 1; e < arguments.length; e++) { var t = arguments[e]; for (var r in t) ({}).hasOwnProperty.call(t, r) && (n[r] = t[r]); } return n; }, _extends.apply(null, arguments); }
const CSS = `
.pa-card{
  background:var(--surface-card);border:1px solid var(--border-subtle);
  border-radius:var(--radius-lg);box-shadow:var(--shadow-sm);
  transition:box-shadow .14s ease,border-color .14s ease,transform .14s ease;
}
.pa-card--pad{padding:var(--space-4);}
.pa-card--interactive{cursor:pointer;}
.pa-card--interactive:hover{box-shadow:var(--shadow-md);border-color:var(--border-default);transform:translateY(-1px);}
.pa-card--interactive:active{transform:translateY(0);box-shadow:var(--shadow-sm);}
.pa-card--interactive:focus-visible{outline:none;box-shadow:var(--focus-ring);}
.pa-card--flat{box-shadow:none;}
`;
if (typeof document !== 'undefined' && !document.getElementById('pa-card-style')) {
  const el = document.createElement('style');
  el.id = 'pa-card-style';
  el.textContent = CSS;
  document.head.appendChild(el);
}

/** Generic white surface: app cards, service cards, summary tiles, panels. */
function Card({
  interactive = false,
  flat = false,
  padded = true,
  as = 'div',
  className = '',
  children,
  ...rest
}) {
  const Tag = as;
  return /*#__PURE__*/React.createElement(Tag, _extends({
    className: `pa-card ${padded ? 'pa-card--pad' : ''} ${interactive ? 'pa-card--interactive' : ''} ${flat ? 'pa-card--flat' : ''} ${className}`
  }, interactive ? {
    tabIndex: 0
  } : {}, rest), children);
}
Object.assign(__ds_scope, { Card });
})(); } catch (e) { __ds_ns.__errors.push({ path: "components/core/Card.jsx", error: String((e && e.message) || e) }); }

// components/core/IconButton.jsx
try { (() => {
function _extends() { return _extends = Object.assign ? Object.assign.bind() : function (n) { for (var e = 1; e < arguments.length; e++) { var t = arguments[e]; for (var r in t) ({}).hasOwnProperty.call(t, r) && (n[r] = t[r]); } return n; }, _extends.apply(null, arguments); }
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
function IconButton({
  size = 'md',
  variant = 'default',
  bordered = false,
  disabled = false,
  label,
  className = '',
  children,
  ...rest
}) {
  return /*#__PURE__*/React.createElement("button", _extends({
    type: "button",
    "aria-label": label,
    title: label,
    disabled: disabled,
    className: `pa-iconbtn pa-iconbtn--${size} ${variant === 'danger' ? 'pa-iconbtn--danger' : ''} ${bordered ? 'pa-iconbtn--bordered' : ''} ${className}`
  }, rest), children);
}
Object.assign(__ds_scope, { IconButton });
})(); } catch (e) { __ds_ns.__errors.push({ path: "components/core/IconButton.jsx", error: String((e && e.message) || e) }); }

// components/core/StatusDot.jsx
try { (() => {
function _extends() { return _extends = Object.assign ? Object.assign.bind() : function (n) { for (var e = 1; e < arguments.length; e++) { var t = arguments[e]; for (var r in t) ({}).hasOwnProperty.call(t, r) && (n[r] = t[r]); } return n; }, _extends.apply(null, arguments); }
const CSS = `
.pa-statusdot{display:inline-flex;align-items:center;gap:var(--space-2);font-size:var(--text-sm);color:var(--text-body);}
.pa-statusdot__dot{width:8px;height:8px;border-radius:var(--radius-full);flex:0 0 auto;position:relative;}
.pa-statusdot__dot--lg{width:10px;height:10px;}
.pa-statusdot--success .pa-statusdot__dot{background:var(--success);}
.pa-statusdot--danger  .pa-statusdot__dot{background:var(--danger);}
.pa-statusdot--warning .pa-statusdot__dot{background:var(--warning);}
.pa-statusdot--neutral .pa-statusdot__dot{background:var(--gray-400);}
.pa-statusdot--accent  .pa-statusdot__dot{background:var(--accent);}
/* soft ring for emphasis */
.pa-statusdot--ring .pa-statusdot__dot::after{content:"";position:absolute;inset:-3px;border-radius:var(--radius-full);background:currentColor;opacity:.18;}
.pa-statusdot--success.pa-statusdot--ring .pa-statusdot__dot{color:var(--success);}
.pa-statusdot--danger.pa-statusdot--ring  .pa-statusdot__dot{color:var(--danger);}
.pa-statusdot--warning.pa-statusdot--ring .pa-statusdot__dot{color:var(--warning);}
`;
if (typeof document !== 'undefined' && !document.getElementById('pa-statusdot-style')) {
  const el = document.createElement('style');
  el.id = 'pa-statusdot-style';
  el.textContent = CSS;
  document.head.appendChild(el);
}

/** Small colored status dot, optionally labelled. valid=green / expired=red / absent=gray. */
function StatusDot({
  status = 'neutral',
  size = 'sm',
  ring = false,
  label = null,
  className = '',
  ...rest
}) {
  return /*#__PURE__*/React.createElement("span", _extends({
    className: `pa-statusdot pa-statusdot--${status} ${ring ? 'pa-statusdot--ring' : ''} ${className}`
  }, rest), /*#__PURE__*/React.createElement("span", {
    className: `pa-statusdot__dot ${size === 'lg' ? 'pa-statusdot__dot--lg' : ''}`
  }), label != null && /*#__PURE__*/React.createElement("span", null, label));
}
Object.assign(__ds_scope, { StatusDot });
})(); } catch (e) { __ds_ns.__errors.push({ path: "components/core/StatusDot.jsx", error: String((e && e.message) || e) }); }

// components/feedback/Banner.jsx
try { (() => {
function _extends() { return _extends = Object.assign ? Object.assign.bind() : function (n) { for (var e = 1; e < arguments.length; e++) { var t = arguments[e]; for (var r in t) ({}).hasOwnProperty.call(t, r) && (n[r] = t[r]); } return n; }, _extends.apply(null, arguments); }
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
const SVG = p => /*#__PURE__*/React.createElement("svg", _extends({
  viewBox: "0 0 24 24",
  fill: "none",
  stroke: "currentColor",
  strokeWidth: "2",
  strokeLinecap: "round",
  strokeLinejoin: "round"
}, p));
const ICONS = {
  info: /*#__PURE__*/React.createElement(SVG, null, /*#__PURE__*/React.createElement("circle", {
    cx: "12",
    cy: "12",
    r: "10"
  }), /*#__PURE__*/React.createElement("path", {
    d: "M12 16v-4M12 8h.01"
  })),
  success: /*#__PURE__*/React.createElement(SVG, null, /*#__PURE__*/React.createElement("circle", {
    cx: "12",
    cy: "12",
    r: "10"
  }), /*#__PURE__*/React.createElement("path", {
    d: "m9 12 2 2 4-4"
  })),
  warning: /*#__PURE__*/React.createElement(SVG, null, /*#__PURE__*/React.createElement("path", {
    d: "m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3Z"
  }), /*#__PURE__*/React.createElement("path", {
    d: "M12 9v4M12 17h.01"
  })),
  error: /*#__PURE__*/React.createElement(SVG, null, /*#__PURE__*/React.createElement("path", {
    d: "M7.86 2h8.28L22 7.86v8.28L16.14 22H7.86L2 16.14V7.86L7.86 2z"
  }), /*#__PURE__*/React.createElement("path", {
    d: "M12 8v4M12 16h.01"
  }))
};

/** Inline alert banner: info / success / warning / error. */
function Banner({
  tone = 'info',
  title = null,
  icon = undefined,
  onClose = null,
  className = '',
  children
}) {
  const ic = icon !== undefined ? icon : ICONS[tone];
  return /*#__PURE__*/React.createElement("div", {
    className: `pa-banner pa-banner--${tone} ${className}`,
    role: tone === 'error' ? 'alert' : 'status'
  }, ic && /*#__PURE__*/React.createElement("span", {
    className: "pa-banner__icon"
  }, ic), /*#__PURE__*/React.createElement("div", {
    className: "pa-banner__body"
  }, title && /*#__PURE__*/React.createElement("p", {
    className: "pa-banner__title"
  }, title), children), onClose && /*#__PURE__*/React.createElement("button", {
    type: "button",
    className: "pa-banner__close",
    "aria-label": "Fermer",
    onClick: onClose
  }, /*#__PURE__*/React.createElement("svg", {
    viewBox: "0 0 24 24",
    fill: "none",
    stroke: "currentColor",
    strokeWidth: "2",
    strokeLinecap: "round",
    strokeLinejoin: "round"
  }, /*#__PURE__*/React.createElement("path", {
    d: "M18 6 6 18M6 6l12 12"
  }))));
}
Object.assign(__ds_scope, { Banner });
})(); } catch (e) { __ds_ns.__errors.push({ path: "components/feedback/Banner.jsx", error: String((e && e.message) || e) }); }

// components/feedback/Dialog.jsx
try { (() => {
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
function Dialog({
  open = true,
  title,
  onClose,
  footer = null,
  width,
  className = '',
  children
}) {
  if (!open) return null;
  return /*#__PURE__*/React.createElement("div", {
    className: "pa-dialog__overlay",
    onMouseDown: e => {
      if (e.target === e.currentTarget && onClose) onClose();
    }
  }, /*#__PURE__*/React.createElement("div", {
    className: `pa-dialog ${className}`,
    role: "dialog",
    "aria-modal": "true",
    style: width ? {
      maxWidth: width
    } : undefined
  }, /*#__PURE__*/React.createElement("div", {
    className: "pa-dialog__head"
  }, /*#__PURE__*/React.createElement("h2", {
    className: "pa-dialog__title"
  }, title), onClose && /*#__PURE__*/React.createElement("button", {
    type: "button",
    className: "pa-dialog__close",
    "aria-label": "Fermer",
    onClick: onClose
  }, /*#__PURE__*/React.createElement("svg", {
    viewBox: "0 0 24 24",
    width: "18",
    height: "18",
    fill: "none",
    stroke: "currentColor",
    strokeWidth: "2",
    strokeLinecap: "round",
    strokeLinejoin: "round"
  }, /*#__PURE__*/React.createElement("path", {
    d: "M18 6 6 18M6 6l12 12"
  })))), /*#__PURE__*/React.createElement("div", {
    className: "pa-dialog__body"
  }, children), footer && /*#__PURE__*/React.createElement("div", {
    className: "pa-dialog__foot"
  }, footer)));
}
Object.assign(__ds_scope, { Dialog });
})(); } catch (e) { __ds_ns.__errors.push({ path: "components/feedback/Dialog.jsx", error: String((e && e.message) || e) }); }

// components/forms/Checkbox.jsx
try { (() => {
function _extends() { return _extends = Object.assign ? Object.assign.bind() : function (n) { for (var e = 1; e < arguments.length; e++) { var t = arguments[e]; for (var r in t) ({}).hasOwnProperty.call(t, r) && (n[r] = t[r]); } return n; }, _extends.apply(null, arguments); }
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
function Checkbox({
  label,
  disabled = false,
  className = '',
  ...rest
}) {
  return /*#__PURE__*/React.createElement("label", {
    className: `pa-check ${disabled ? 'pa-check--disabled' : ''} ${className}`
  }, /*#__PURE__*/React.createElement("input", _extends({
    type: "checkbox",
    disabled: disabled
  }, rest)), /*#__PURE__*/React.createElement("span", {
    className: "pa-check__box"
  }, /*#__PURE__*/React.createElement("svg", {
    viewBox: "0 0 24 24",
    fill: "none",
    stroke: "currentColor",
    strokeWidth: "3.5",
    strokeLinecap: "round",
    strokeLinejoin: "round"
  }, /*#__PURE__*/React.createElement("polyline", {
    points: "20 6 9 17 4 12"
  }))), label != null && /*#__PURE__*/React.createElement("span", null, label));
}
Object.assign(__ds_scope, { Checkbox });
})(); } catch (e) { __ds_ns.__errors.push({ path: "components/forms/Checkbox.jsx", error: String((e && e.message) || e) }); }

// components/forms/Field.jsx
try { (() => {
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
function Field({
  label,
  htmlFor,
  required = false,
  hint = null,
  error = null,
  className = '',
  children
}) {
  return /*#__PURE__*/React.createElement("div", {
    className: `pa-field ${className}`
  }, label && /*#__PURE__*/React.createElement("label", {
    className: "pa-field__label",
    htmlFor: htmlFor
  }, label, required && /*#__PURE__*/React.createElement("span", {
    className: "pa-field__req"
  }, "*")), children, (error || hint) && /*#__PURE__*/React.createElement("span", {
    className: `pa-field__hint ${error ? 'pa-field__hint--error' : ''}`
  }, error || hint));
}
Object.assign(__ds_scope, { Field });
})(); } catch (e) { __ds_ns.__errors.push({ path: "components/forms/Field.jsx", error: String((e && e.message) || e) }); }

// components/forms/Input.jsx
try { (() => {
function _extends() { return _extends = Object.assign ? Object.assign.bind() : function (n) { for (var e = 1; e < arguments.length; e++) { var t = arguments[e]; for (var r in t) ({}).hasOwnProperty.call(t, r) && (n[r] = t[r]); } return n; }, _extends.apply(null, arguments); }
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
function Input({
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
  const input = /*#__PURE__*/React.createElement("input", _extends({
    type: effType,
    className: `pa-input ${mono ? 'pa-input--mono' : ''} ${invalid ? 'pa-input--invalid' : ''} ${className}`
  }, rest));
  if (!isPassword && !leadingIcon) return input;
  return /*#__PURE__*/React.createElement("span", {
    className: "pa-inputwrap"
  }, leadingIcon && /*#__PURE__*/React.createElement("span", {
    className: "pa-inputwrap__lead"
  }, leadingIcon), input, isPassword && /*#__PURE__*/React.createElement("button", {
    type: "button",
    className: "pa-inputwrap__icon",
    "aria-label": reveal ? 'Masquer' : 'Afficher',
    onClick: () => setReveal(v => !v)
  }, reveal ? /*#__PURE__*/React.createElement("svg", {
    viewBox: "0 0 24 24",
    fill: "none",
    stroke: "currentColor",
    strokeWidth: "2",
    strokeLinecap: "round",
    strokeLinejoin: "round"
  }, /*#__PURE__*/React.createElement("path", {
    d: "M9.88 9.88a3 3 0 1 0 4.24 4.24"
  }), /*#__PURE__*/React.createElement("path", {
    d: "M10.73 5.08A10.43 10.43 0 0 1 12 5c7 0 10 7 10 7a13.16 13.16 0 0 1-1.67 2.68"
  }), /*#__PURE__*/React.createElement("path", {
    d: "M6.61 6.61A13.526 13.526 0 0 0 2 12s3 7 10 7a9.74 9.74 0 0 0 5.39-1.61"
  }), /*#__PURE__*/React.createElement("line", {
    x1: "2",
    x2: "22",
    y1: "2",
    y2: "22"
  })) : /*#__PURE__*/React.createElement("svg", {
    viewBox: "0 0 24 24",
    fill: "none",
    stroke: "currentColor",
    strokeWidth: "2",
    strokeLinecap: "round",
    strokeLinejoin: "round"
  }, /*#__PURE__*/React.createElement("path", {
    d: "M2 12s3-7 10-7 10 7 10 7-3 7-10 7-10-7-10-7Z"
  }), /*#__PURE__*/React.createElement("circle", {
    cx: "12",
    cy: "12",
    r: "3"
  }))));
}
Object.assign(__ds_scope, { Input });
})(); } catch (e) { __ds_ns.__errors.push({ path: "components/forms/Input.jsx", error: String((e && e.message) || e) }); }

// components/forms/Select.jsx
try { (() => {
function _extends() { return _extends = Object.assign ? Object.assign.bind() : function (n) { for (var e = 1; e < arguments.length; e++) { var t = arguments[e]; for (var r in t) ({}).hasOwnProperty.call(t, r) && (n[r] = t[r]); } return n; }, _extends.apply(null, arguments); }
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
function Select({
  options = null,
  invalid = false,
  className = '',
  children,
  ...rest
}) {
  return /*#__PURE__*/React.createElement("span", {
    className: "pa-selectwrap"
  }, /*#__PURE__*/React.createElement("select", _extends({
    className: `pa-select ${className}`,
    style: invalid ? {
      borderColor: 'var(--danger)'
    } : undefined
  }, rest), options ? options.map(o => /*#__PURE__*/React.createElement("option", {
    key: o.value,
    value: o.value
  }, o.label)) : children), /*#__PURE__*/React.createElement("span", {
    className: "pa-selectwrap__chev"
  }, /*#__PURE__*/React.createElement("svg", {
    viewBox: "0 0 24 24",
    fill: "none",
    stroke: "currentColor",
    strokeWidth: "2",
    strokeLinecap: "round",
    strokeLinejoin: "round"
  }, /*#__PURE__*/React.createElement("path", {
    d: "m6 9 6 6 6-6"
  }))));
}
Object.assign(__ds_scope, { Select });
})(); } catch (e) { __ds_ns.__errors.push({ path: "components/forms/Select.jsx", error: String((e && e.message) || e) }); }

// components/navigation/Menu.jsx
try { (() => {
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
 * Le panneau est porte dans document.body (position:fixed calculee depuis le
 * declencheur) : un ancestor avec overflow:hidden (carte, table arrondie) ne
 * le decoupe plus. */
function Menu({
  trigger,
  items = [],
  align = 'right',
  className = ''
}) {
  const [open, setOpen] = React.useState(false);
  const [pos, setPos] = React.useState(null);
  const ref = React.useRef(null);
  const popRef = React.useRef(null);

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
    const onDoc = e => {
      if (ref.current && ref.current.contains(e.target)) return;
      if (popRef.current && popRef.current.contains(e.target)) return;
      setOpen(false);
    };
    const onEscape = e => { if (e.key === 'Escape') setOpen(false); };
    const onClose = () => setOpen(false);
    document.addEventListener('mousedown', onDoc);
    document.addEventListener('keydown', onEscape);
    window.addEventListener('scroll', onClose, true);
    window.addEventListener('resize', onClose);
    return () => {
      document.removeEventListener('mousedown', onDoc);
      document.removeEventListener('keydown', onEscape);
      window.removeEventListener('scroll', onClose, true);
      window.removeEventListener('resize', onClose);
    };
  }, [open]);

  return /*#__PURE__*/React.createElement("span", {
    className: `pa-menu ${className}`,
    ref: ref
  }, /*#__PURE__*/React.createElement("span", {
    onClick: () => setOpen(v => !v)
  }, trigger), open && pos && ReactDOM.createPortal(
    /*#__PURE__*/React.createElement("div", {
      className: "pa-menu__pop",
      style: pos,
      role: "menu",
      ref: popRef
    }, items.map((it, i) => it.separator ? /*#__PURE__*/React.createElement("div", {
      key: i,
      className: "pa-menu__sep"
    }) : /*#__PURE__*/React.createElement("button", {
      key: i,
      role: "menuitem",
      className: `pa-menu__item ${it.danger ? 'pa-menu__item--danger' : ''}`,
      onClick: () => {
        setOpen(false);
        it.onClick && it.onClick();
      }
    }, it.icon, it.label))),
    document.body
  ));
}
Object.assign(__ds_scope, { Menu });
})(); } catch (e) { __ds_ns.__errors.push({ path: "components/navigation/Menu.jsx", error: String((e && e.message) || e) }); }

// components/navigation/Tabs.jsx
try { (() => {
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
function Tabs({
  items = [],
  active,
  onChange,
  className = ''
}) {
  return /*#__PURE__*/React.createElement("div", {
    className: `pa-tabs ${className}`,
    role: "tablist"
  }, items.map(t => /*#__PURE__*/React.createElement("button", {
    key: t.id,
    role: "tab",
    "aria-selected": t.id === active,
    className: `pa-tab ${t.id === active ? 'pa-tab--active' : ''}`,
    onClick: () => onChange && onChange(t.id)
  }, t.icon, t.label, t.count != null && /*#__PURE__*/React.createElement("span", {
    className: "pa-tab__count"
  }, t.count))));
}
Object.assign(__ds_scope, { Tabs });
})(); } catch (e) { __ds_ns.__errors.push({ path: "components/navigation/Tabs.jsx", error: String((e && e.message) || e) }); }

__ds_ns.Badge = __ds_scope.Badge;

__ds_ns.Button = __ds_scope.Button;

__ds_ns.Card = __ds_scope.Card;

__ds_ns.IconButton = __ds_scope.IconButton;

__ds_ns.StatusDot = __ds_scope.StatusDot;

__ds_ns.Banner = __ds_scope.Banner;

__ds_ns.Dialog = __ds_scope.Dialog;

__ds_ns.Checkbox = __ds_scope.Checkbox;

__ds_ns.Field = __ds_scope.Field;

__ds_ns.Input = __ds_scope.Input;

__ds_ns.Select = __ds_scope.Select;

__ds_ns.Menu = __ds_scope.Menu;

__ds_ns.Tabs = __ds_scope.Tabs;

})();
