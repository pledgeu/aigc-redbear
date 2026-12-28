/** @type {import('tailwindcss').Config} */
export default {
  content: ["./src/pages/landing/**/*.{vue,ts}"],
  important: ".landing-page",
  corePlugins: {
    preflight: false,
  },
  theme: {
    extend: {},
  },
  plugins: [],
};
