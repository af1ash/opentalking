/** Adapt upstream CSS only; video pixels, filters and canvas rendering stay intact. */
export function themeOmniclipCss(css: string): string {
  return css.replace(/((?:background(?:-color)?|color|border(?:-(?:top|right|bottom|left))?(?:-color)?|fill|stroke)\s*:\s*)([^;{}]+)/gi, (_, property: string, value: string) => {
    const background = property.toLowerCase().startsWith("background");
    const border = property.toLowerCase().startsWith("border");
    const palette: Record<string, string> = {
      "#000": "#f1f5f9", "#000000": "#f1f5f9", black: "#f1f5f9",
      "#111": "#f8fafc", "#101010": "#f8fafc", "#151618": "#ffffff",
      "#1a1a1a": "#f8fafc", "#1d1c1c": "#f1f5f9", "#222": "#f1f5f9",
      "#333": "#e2e8f0", "#444": "#cbd5e1",
      "#fff": background ? "#ffffff" : border ? "#e2e8f0" : "#334155",
      "#ffffff": background ? "#ffffff" : border ? "#e2e8f0" : "#334155",
      white: background ? "#ffffff" : border ? "#e2e8f0" : "#334155",
      "#fff8": "#64748b", "#fffa": "#475569", "#fffc": "#334155",
      gray: "#64748b", grey: "#64748b", yellow: "#0891b2", lime: "#06b6d4",
    };
    return property + value.replace(/#[\da-f]{3,8}\b|\b(?:white|black|gray|grey|yellow|lime)\b|rgb\(\s*26\s*,\s*26\s*,\s*26\s*\)/gi,
      token => token.toLowerCase().startsWith("rgb(") ? "#f8fafc" : palette[token.toLowerCase()] ?? token);
  });
}
