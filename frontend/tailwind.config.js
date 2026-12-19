/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html","./src/**/*.{js,ts,jsx,tsx}"],
  theme: { extend: {
    colors: {
      'bg-start':'#f5f6f7','bg-end':'#f5f6f7','card-bg':'#ffffff','card-border':'#e0e4e7',
      'primary':'#21634d','dark':'#202a30','success':'#21634d','warning':'#91600c','error':'#b43c39','neutral':'#68757d','text-main':'#202a30','text-secondary':'#68757d'
    },
    fontFamily:{sans:['Segoe UI','Inter','system-ui','sans-serif']},
    borderRadius:{card:'10px',button:'7px'}
  }},
  plugins: [],
};
