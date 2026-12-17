# Compiled Tailwind CSS for the SceneryX window

`web/index.html` no longer runs Tailwind inside the window at every start (the
old `web/vendor/tailwindcss.js` runtime re-scanned the whole page on every
change). The utility classes are compiled once into
`web/vendor/tailwind.compiled.css`, which is committed.

Rebuild it after adding new Tailwind classes to `web/index.html` or `web/*.js`:

```
cd tools/build_css
npm install
npm run build
```

Notes
- Do not build class names from pieces (`'text-' + color + '-400'`): Tailwind only
  sees class names written in full in the source files.
- The theme (fonts, `sx-*` colours) lives in `tailwind.config.js`.
- If the compiled file is missing, `index.html` falls back to the old runtime.
- Fonts are local: `web/fonts/` (Plus Jakarta Sans, JetBrains Mono, SIL OFL 1.1)
  and `web/webfonts/` (Font Awesome Free 6.4.0).
