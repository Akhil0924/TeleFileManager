/** @type {import('tailwindcss').Config} */
export default {
  darkMode: 'class',
  content: ['./index.html', './src/**/*.{js,jsx,ts,tsx}'],
  theme: {
    extend: {
      colors: {
        brand: {
          50: '#eff8ff',
          100: '#dff0ff',
          200: '#b8e3ff',
          300: '#78cdff',
          400: '#31b4ff',
          500: '#0699f1',
          600: '#0079ce',
          700: '#0061a7',
          800: '#03528a',
          900: '#094572',
        },
      },
    },
  },
  plugins: [],
};
