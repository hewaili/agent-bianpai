/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{vue,ts}'],
  theme: {
    extend: {
      colors: {
        canvas: '#f5f7fb',
        surface: { DEFAULT: '#ffffff', 2: '#f8fafc', 3: '#f1f5f9' },
        line: { DEFAULT: '#e6eaf2', strong: '#cbd5e1' },
        ink: { DEFAULT: '#0f172a', 2: '#475569', 3: '#64748b' },
        primary: { DEFAULT: '#4f46e5', hover: '#4338ca', soft: '#eef2ff' },
        ok: { DEFAULT: '#059669', soft: '#ecfdf5' },
        warn: { DEFAULT: '#d97706', soft: '#fffbeb' },
        danger: { DEFAULT: '#dc2626', soft: '#fef2f2' },
        info: { DEFAULT: '#2563eb', soft: '#eff6ff' },
        sidebar: { DEFAULT: '#0b1120', 2: '#111a2e' },
      },
      fontFamily: {
        sans: ['Inter', 'PingFang SC', 'Microsoft YaHei', 'sans-serif'],
        mono: ['JetBrains Mono', 'ui-monospace', 'monospace'],
      },
      boxShadow: {
        card: '0 4px 14px -2px rgba(15,23,42,0.07), 0 2px 6px -1px rgba(15,23,42,0.04)',
      },
      borderRadius: { xl2: '12px' },
    },
  },
  plugins: [],
}
