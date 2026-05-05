export const surfaceTokens = {
  base: "#0B0D10",
  raised: "#12161B",
  elevated: "#1A2027",
  overlay: "#222A33",
  floating: "#2B3540",
} as const;

// Status colors are reserved for semantic state only, not decoration.
export const statusTokens = {
  ok: "#22C55E",
  warning: "#F59E0B",
  critical: "#EF4444",
  info: "#06B6D4",
} as const;

export const colorTokens = {
  surface: surfaceTokens,
  status: statusTokens,
} as const;

export type SurfaceToken = keyof typeof surfaceTokens;
export type StatusToken = keyof typeof statusTokens;
