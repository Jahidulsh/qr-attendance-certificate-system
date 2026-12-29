// Colours, font and corners for the Tailwind classes. The colours come from the BUBT campus photo:
// night sky (navy), university buses (brand) and window light (sun).
window.tailwindSettings = {
  theme: {
    extend: {
      fontFamily: { sans: ["Archivo", "Segoe UI", "Arial", "sans-serif"] },
      colors: {
        navy: "#101d3a",
        sun: "#f7c948",
        brand: {
          50: "#eef4fd", 100: "#dbe7fa", 200: "#b9d0f4", 300: "#8bb0ea", 400: "#5b8bdd", 500: "#356bc9",
          600: "#2456b0", 700: "#1c4794", 800: "#183a78", 900: "#142d5b"
        }
      }
    }
  }
};
// "tailwind" exists only when the online script has loaded. Offline, theme/tailwind.css is used.
if (window.tailwind) window.tailwind.config = window.tailwindSettings;
