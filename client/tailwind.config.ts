import type { Config } from "tailwindcss";

export default {
  content: ["./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        brand: {
          black:    "#000000",
          surface:  "#0D0D0D",
          border:   "#1A1A1A",
          text:     "#EBEBEB",
          muted:    "#606060",
          accent:   "#00FFFF",
          warning:  "#FF4500",
          critical: "#FF2E2E",
          lime:     "#39FF14",
          gold:     "#FFD700",
          tomato:   "#FF6347",
        },
      },
    },
  },
  plugins: [],
} satisfies Config;
