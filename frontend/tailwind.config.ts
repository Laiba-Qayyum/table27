import type { Config } from "tailwindcss";

const config: Config = {
  content: ["./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        ink: { DEFAULT: "#0b0b12", soft: "#14141f", line: "#262636" },
        gold: { DEFAULT: "#e8c26a", soft: "#f3dca4", deep: "#b8913a" },
      },
      fontFamily: { display: ["Georgia", "serif"] },
    },
  },
  plugins: [],
};
export default config;
