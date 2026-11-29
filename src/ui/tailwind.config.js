/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,ts,jsx,tsx}'],
  theme: {
    extend: {
      colors: {
        obsidian: '#070A16',
        surface: '#0C1124',
        surfaceHover: '#111833',
        borderHair: '#1E2647',
        textPrimary: '#E6E9F5',
        textMuted: '#7D86A6',
        cobalt: '#3354FF',
        emeraldOps: '#10B981',
        amberOps: '#F59E0B',
        crimsonOps: '#EF4444',
      },
      fontFamily: {
        sans: ['Inter', 'ui-sans-serif', 'system-ui', '-apple-system', 'sans-serif'],
        mono: ['JetBrains Mono', 'IBM Plex Mono', 'ui-monospace', 'SFMono-Regular', 'Consolas', 'monospace'],
      },
    },
  },
  plugins: [],
};
