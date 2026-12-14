// Tailwind build for the SceneryX desktop window (web/index.html).
// Same theme as the old in-browser runtime configuration that used to sit in index.html.
const path = require('path');
const web = (p) => path.join(__dirname, '..', '..', 'web', p).replace(/\\/g, '/');

module.exports = {
  content: [
    web('index.html'),
    web('splash.html'),
    web('*.js'),
  ],
  theme: {
    extend: {
      fontFamily: {
        sans: ['"Plus Jakarta Sans"', '-apple-system', 'BlinkMacSystemFont', '"Segoe UI"', 'Roboto', 'sans-serif'],
        mono: ['"JetBrains Mono"', 'ui-monospace', 'monospace'],
      },
      colors: {
        sx: {
          canvas: '#090D16',
          window: '#0F172A',
          'border-window': '#263244',
          card: '#131C2B',
          'border-card': '#263244',
          input: '#090D16',
          'border-input': '#263244',
          cyan: '#0284C7',
          emerald: '#059669',
          amber: '#D97706',
          red: '#DC2626',
          text: '#F1F5F9',
          muted: '#94A3B8',
          micro: '#64748B',
        },
      },
    },
  },
  plugins: [],
};
