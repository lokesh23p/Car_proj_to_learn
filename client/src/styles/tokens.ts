export const surfaceTokens = {
  base: "#000000",
  raised: "#04131B",
  elevated: "#0E3B4B",
  overlay: "#031018",
  floating: "#1D5E74",
} as const;

// Status colors are reserved for semantic state only, not decoration.
/** Tecnod8 HUD semantic palette (--t8-cyan / --t8-orange / --t8-red) */
export const statusTokens = {
  ok: "#00E5FF",
  warning: "#FF6D00",
  critical: "#FF1744",
  info: "#00E5FF",
} as const;

export const colorTokens = {
  surface: surfaceTokens,
  status: statusTokens,
} as const;

export type SurfaceToken = keyof typeof surfaceTokens;
export type StatusToken = keyof typeof statusTokens;
