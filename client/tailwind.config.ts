import type { Config } from "tailwindcss";

export default {
  content: ["./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        brand: {
          black:    "#000000",
          surface:  "#020A0D",
          border:   "#0F4550",
          text:     "#D6F4FA",
          muted:    "#7FAAB5",
          accent:   "#00E5FF",
          warning:  "#00B4CC",
          critical: "#80F2FF",
          lime:     "#00E5FF",
          gold:     "#00B4CC",
          tomato:   "#80F2FF",
        },
      },
    },
  },
  plugins: [],
} satisfies Config;
