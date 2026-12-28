/** @type {import('tailwindcss').Config} */
export default {
  content: [
    "./src/views/Landing/**/*.{vue,ts}",
    "./src/components/langding_component/**/*.vue",
  ],
  important: ".landing-page",
  corePlugins: {
    preflight: false,
  },
  theme: {
    extend: {},
  },
  plugins: [],
};
