/** @type {import('tailwindcss').Config} */
export default {
  content: [
    "./index.html",
    "./src/**/*.{js,ts,jsx,tsx}",
  ],
  theme: {
    extend: {
      colors: {
        'bg-start': '#C7D2FE',
        'bg-end': '#E0E7FF',
        'card-bg': 'rgba(255, 255, 255, 0.55)',
        'card-border': 'rgba(255, 255, 255, 0.3)',
        'primary': '#7C5CFC',
        'dark': '#1E1B4B',
        'success': '#10B981',
        'warning': '#F59E0B',
        'error': '#EF4444',
        'neutral': '#94A3B8',
        'text-main': '#1E293B',
        'text-secondary': '#64748B',
      },
      fontFamily: {
        sans: ['Inter', 'system-ui', 'sans-serif'],
      },
      borderRadius: {
        'card': '20px',
        'button': '12px',
      },
    },
  },
  plugins: [],
}