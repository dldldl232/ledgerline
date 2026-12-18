import type { Config } from "tailwindcss";

const config: Config = {
  content: ["./src/**/*.{js,ts,jsx,tsx,mdx}"],
  theme: {
    extend: {
      colors: {
        ink: {
          950: "#0b1220",
          900: "#111a2b",
          800: "#1a2740",
          700: "#243552",
          500: "#6b7c99",
          300: "#a8b4c8",
          100: "#e8eef7",
        },
        mint: {
          400: "#3ecf8e",
          500: "#22b573",
        },
        coral: {
          400: "#f07167",
        },
        gold: {
          400: "#e0b84a",
        },
      },
      fontFamily: {
        display: ["var(--font-display)", "Georgia", "serif"],
        sans: ["var(--font-sans)", "ui-sans-serif", "system-ui", "sans-serif"],
        mono: ["var(--font-mono)", "ui-monospace", "monospace"],
      },
      boxShadow: {
        panel: "0 18px 50px rgba(8, 16, 32, 0.35)",
      },
      backgroundImage: {
        grid: "linear-gradient(rgba(232,238,247,0.04) 1px, transparent 1px), linear-gradient(90deg, rgba(232,238,247,0.04) 1px, transparent 1px)",
      },
      backgroundSize: {
        grid: "28px 28px",
      },
    },
  },
  plugins: [],
};

export default config;
