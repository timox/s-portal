#!/usr/bin/env node
/* Précompilation du front portail.
 *
 * Le front est une collection de scripts GLOBAUX (window.X) chargés dans un ordre
 * précis — PAS des modules ES. On ne bundle donc pas : on transpile chaque .jsx
 * en .js (JSX -> React.createElement) en gardant fichiers + ordre, et on réécrit
 * index.html pour charger les .js compilés en <script> classiques, SANS
 * @babel/standalone (fini la compilation dans le navigateur : plus de page
 * blanche, plus du warning "in-browser Babel transformer").
 *
 * Entrée  : www/  (source, .jsx + .js + assets)
 * Sortie  : dist/ (tous les assets + .jsx transpilés en .js + index.html de prod)
 */
const fs = require('fs');
const path = require('path');
const babel = require('@babel/core');

const SRC = path.join(__dirname, 'www');
const OUT = path.join(__dirname, 'dist');

function rmrf(p) { fs.rmSync(p, { recursive: true, force: true }); }
function transform(code, filename) {
  return babel.transformSync(code, {
    filename,
    presets: [require('@babel/preset-react')],
    // Pas de transform de modules : ce sont des scripts globaux.
    babelrc: false, configFile: false,
    comments: false, compact: false,
  }).code;
}

rmrf(OUT);
fs.mkdirSync(OUT, { recursive: true });

// 1) Miroir RÉCURSIF de www/ dans dist/ : transpiler les .jsx -> .js, copier tout
//    le reste tel quel (y compris les sous-dossiers : tokens/*.css, images…).
function walk(dir, rel) {
  for (const name of fs.readdirSync(dir)) {
    const src = path.join(dir, name);
    const r = rel ? rel + '/' + name : name;
    if (fs.statSync(src).isDirectory()) {
      fs.mkdirSync(path.join(OUT, r), { recursive: true });
      walk(src, r);
    } else if (name.endsWith('.jsx')) {
      const js = transform(fs.readFileSync(src, 'utf8'), name);
      fs.writeFileSync(path.join(OUT, r.replace(/\.jsx$/, '.js')), js);
    } else if (r !== 'index.html') {
      fs.copyFileSync(src, path.join(OUT, r));
    }
  }
}
walk(SRC, '');

// 2) index.html de prod : depuis la source, on
//    - retire le <script ...@babel/standalone...>
//    - remplace <script type="text/babel" src="X.jsx"> -> <script src="X.js">
//    - compile le <script type="text/babel" data-presets="react"> inline -> app-main.js
let html = fs.readFileSync(path.join(SRC, 'index.html'), 'utf8');

html = html.replace(/^\s*<script[^>]*@babel\/standalone[^>]*><\/script>\s*$/m, '');
html = html.replace(/<script\s+type="text\/babel"\s+src="([^"]+)\.jsx"><\/script>/g,
                    '<script src="$1.js"></script>');

// Bloc App inline (text/babel data-presets) -> app-main.js + <script src>.
const inline = html.match(/<script\s+type="text\/babel"\s+data-presets="react">([\s\S]*?)<\/script>/);
if (!inline) { console.error('build: bloc App inline introuvable'); process.exit(1); }
fs.writeFileSync(path.join(OUT, 'app-main.js'), transform(inline[1], 'app-main.jsx'));
html = html.replace(inline[0], '<script src="app-main.js"></script>');

// Bibliotheques et polices servies par le portail lui-meme : plus aucune dependance a
// Internet a l'execution (un CDN bloque ou un DNS qui ne resout pas laissait le portail
// bloque sur « Chargement du portail… »). Les paquets sont installes par Dockerfile.web.
const NODE_MODULES = path.join(__dirname, 'node_modules');
const VENDOR = [
  ['react', 'react/umd/react.production.min.js', 'react@[^"]+/umd/react\\.development\\.js'],
  ['react-dom', 'react-dom/umd/react-dom.production.min.js', 'react-dom@[^"]+/umd/react-dom\\.development\\.js'],
  ['lucide', 'lucide/dist/umd/lucide.min.js', 'lucide@[^"]+/dist/umd/lucide\\.min\\.js'],
];
fs.mkdirSync(path.join(OUT, 'vendor', 'fonts'), { recursive: true });
for (const [name, file, urlPattern] of VENDOR) {
  const dest = 'vendor/' + path.basename(file);
  fs.copyFileSync(path.join(NODE_MODULES, file), path.join(OUT, dest));
  const tag = new RegExp('<script[^>]*src="https://unpkg\\.com/' + urlPattern + '"[^>]*></script>');
  if (!tag.test(html)) { console.error('build: balise ' + name + ' introuvable dans index.html'); process.exit(1); }
  html = html.replace(tag, '<script src="' + dest + '"></script>');
}
for (const pkg of ['public-sans', 'jetbrains-mono']) {
  const dir = path.join(NODE_MODULES, '@fontsource', pkg, 'files');
  for (const f of fs.readdirSync(dir).filter(f => /-latin-(400|500|600|700)-normal\.woff2$/.test(f))) {
    fs.copyFileSync(path.join(dir, f), path.join(OUT, 'vendor', 'fonts', f));
  }
}

fs.writeFileSync(path.join(OUT, 'index.html'), html);

// Garde : le front livre ne doit rien charger depuis l'exterieur.
const externes = ['index.html', 'tokens/fonts.css'].filter(f => /unpkg\.com|googleapis|gstatic/.test(fs.readFileSync(path.join(OUT, f), 'utf8')));
if (externes.length) { console.error('build: ressource externe dans ' + externes.join(', ')); process.exit(1); }
console.log('build OK :', fs.readdirSync(OUT).filter(f => f.endsWith('.js')).length, 'fichiers .js,', 'index.html prod (sans babel-standalone, sans ressource externe)');
