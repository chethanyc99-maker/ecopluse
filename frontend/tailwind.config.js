/** @type {import('tailwindcss').Config} */
export default {
  darkMode: "class",
  content: ["./index.html", "./src/**/*.{js,ts,jsx,tsx}"],
  theme: {
    extend: {
      colors: {
        forest: {
          950: "#071512",
          900: "#0B1B17",
          850: "#10231E",
          800: "#142B25",
          700: "#1B3A32",
          600: "#244D42",
        },
        ep: {
          bg: "#071512",
          card: "#10231E",
          recessed: "#0B1B17",
          green: "#18C995",
          teal: "#36BFC4",
          warn: "#F4B942",
          danger: "#F06464",
          text: "#E8F5EF",
          muted: "#91AAA0",
        },
      },
      fontFamily: {
        sans: ['"Plus Jakarta Sans"', "Inter", "system-ui", "sans-serif"],
        mono: ['"JetBrains Mono"', "ui-monospace", "SFMono-Regular", "monospace"],
      },
      boxShadow: {
        glass: "0 12px 32px -10px rgba(0, 0, 0, 0.48), inset 0 1px 0 0 rgba(232, 245, 239, 0.06)",
        "glow-emerald": "0 8px 20px -6px rgba(24, 201, 149, 0.25)",
        "glow-cyan": "0 8px 20px -6px rgba(54, 191, 196, 0.25)",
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
