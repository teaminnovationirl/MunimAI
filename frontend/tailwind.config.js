/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        munim: {
          maroon: "#6E1A26",
          marigold: "#E8971A",
          teal: "#1B7A68",
          orange: "#C2410C",
          slate: "#5B6470",
          navy: "#2E4A7D",
          bg: "#F3F4F6",
        },
      },
      keyframes: {
        rise: {
          "0%": { opacity: "0", transform: "translateY(10px)" },
          "100%": { opacity: "1", transform: "translateY(0)" },
        },
      },
      animation: {
        rise: "rise 520ms cubic-bezier(0.2, 0.7, 0.2, 1) both",
      },
      fontFamily: {
        sans: [
          '"Noto Sans"',
          '"Noto Sans Kannada"',
          '"Noto Sans Devanagari"',
          "system-ui",
          "sans-serif",
        ],
        heading: [
          '"Plus Jakarta Sans"',
          '"Noto Sans"',
          '"Noto Sans Kannada"',
          '"Noto Sans Devanagari"',
          "sans-serif",
        ],
      },
    },
  },
  plugins: [],
};
