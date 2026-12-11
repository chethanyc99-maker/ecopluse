/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,ts,jsx,tsx}"],
  theme: {
    extend: {
      colors: {
        forest: {
          950: "#020b08",
          900: "#061510",
          850: "#091f18",
          800: "#0e2b21",
          700: "#153d30",
          600: "#1e5644",
        },
      },
      fontFamily: {
        sans: ['"Plus Jakarta Sans"', "Inter", "system-ui", "sans-serif"],
        mono: ['"JetBrains Mono"', "ui-monospace", "SFMono-Regular", "monospace"],
      },
      boxShadow: {
        glass: "0 18px 45px -15px rgba(0, 0, 0, 0.65), inset 0 1px 0 0 rgba(167, 243, 208, 0.08)",
        "glow-emerald": "0 0 28px -6px rgba(16, 185, 129, 0.4)",
        "glow-cyan": "0 0 28px -6px rgba(6, 182, 212, 0.38)",
      },
      animation: {
        "pulse-slow": "pulse 3.2s cubic-bezier(0.4, 0, 0.6, 1) infinite",
        "fade-in": "fadeIn 0.28s cubic-bezier(0.16, 1, 0.3, 1) forwards",
        "slide-up": "slideUp 0.36s cubic-bezier(0.16, 1, 0.3, 1) forwards",
      },
      keyframes: {
        fadeIn: {
          "0%": { opacity: "0", transform: "translateY(6px)" },
          "100%": { opacity: "1", transform: "translateY(0)" },
        },
        slideUp: {
          "0%": { opacity: "0", transform: "translateY(12px)" },
          "100%": { opacity: "1", transform: "translateY(0)" },
        },
      },
    },
  },
  plugins: [],
};
