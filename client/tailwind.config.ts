import type { Config } from "tailwindcss";

export default {
  content: ["./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        brand: {
          black:    "#000000",
          surface:  "#04131B",
          border:   "#0E3B4B",
          text:     "#9AEAF8",
          muted:    "#5FA4B8",
          /** Aligns with Tecnod8 HUD --t8-cyan */
          accent:   "#00E5FF",
          /** Tecnod8 accent orange --t8-orange */
          orange:   "#FF6D00",
          warning:  "#FF6D00",
          critical: "#FF1744",
          lime:     "#00FF88",
          gold:     "#FF6D00",
          tomato:   "#FF1744",
        },
      },
    },
  },
  plugins: [],
} satisfies Config;
