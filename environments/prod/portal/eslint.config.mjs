// Détection de code mort du front (scripts globaux window.X, pas des modules ES).
// Usage : cd environments/prod/portal && npm install && npm run lint
//
// no-unused-vars = le signal fiable ici (composants destructurés/vars/params jamais
// utilisés). eslint-plugin-react (jsx-uses-vars) est INDISPENSABLE : sans lui, tout
// composant utilisé en JSX (<Button/>) est vu comme "inutilisé" -> faux positifs.
import babelParser from '@babel/eslint-parser';
import react from 'eslint-plugin-react';

export default [
  { ignores: ['www/_ds_bundle.js', 'dist/**', 'node_modules/**'] },
  {
    files: ['www/**/*.js', 'www/**/*.jsx'],
    plugins: { react },
    languageOptions: {
      ecmaVersion: 2022,
      sourceType: 'script',
      parser: babelParser,
      parserOptions: {
        requireConfigFile: false,
        babelOptions: { presets: ['@babel/preset-react'] },
        ecmaFeatures: { jsx: true },
      },
      globals: {
        window: 'readonly', document: 'readonly', navigator: 'readonly',
        React: 'readonly', ReactDOM: 'readonly', fetch: 'readonly', console: 'readonly',
        setTimeout: 'readonly', clearTimeout: 'readonly', setInterval: 'readonly', clearInterval: 'readonly',
        localStorage: 'readonly', sessionStorage: 'readonly', URL: 'readonly', Promise: 'readonly',
        MutationObserver: 'readonly', Blob: 'readonly', FormData: 'readonly', location: 'readonly',
        alert: 'readonly', confirm: 'readonly', atob: 'readonly', btoa: 'readonly',
        TextEncoder: 'readonly', requestAnimationFrame: 'readonly', EventSource: 'readonly', Event: 'readonly',
      },
    },
    rules: {
      'react/jsx-uses-vars': 'error',
      'react/jsx-uses-react': 'error',
      'no-unused-vars': ['warn', { args: 'after-used', varsIgnorePattern: '^_', caughtErrors: 'none' }],
    },
  },
];
