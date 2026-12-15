/** @type {import('tailwindcss').Config} */
module.exports = {
  content: ["./app/**/*.{ts,tsx}", "./components/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        ink: { 50: "#f7f6f4", 100: "#efeeeb", 200: "#e2e0dc", 300: "#c9c6c0", 400: "#a09c95", 500: "#7c7871", 600: "#5f5c56", 700: "#45433f", 800: "#2e2d2a", 900: "#1c1b19", 950: "#121211" },
        brand: { 500: "#3e6fd9", 600: "#2f5cc0", 700: "#244a9c" },
        sage: "#8dbf8a", sky: "#3e6fd9", tang: "#f08c3e", violet: "#6b5bd6", blush: "#f2b8c2", sand: "#d8cbb8",
      },
      borderRadius: { card: "28px" },
      boxShadow: { soft: "0 1px 2px rgba(20,18,15,0.04), 0 18px 40px -18px rgba(20,18,15,0.18)", pill: "0 1px 2px rgba(20,18,15,0.05), 0 8px 24px -12px rgba(20,18,15,0.18)" },
      fontFamily: { sans: ["Inter", "ui-sans-serif", "system-ui", "-apple-system", "Segoe UI", "sans-serif"] },
    },
  },
  plugins: [],
};
