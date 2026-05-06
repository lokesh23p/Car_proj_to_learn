export const surfaceTokens = {
  base: "#000000",
  raised: "#020A0D",
  elevated: "#0F4550",
  overlay: "#041218",
  floating: "#2A6A75",
} as const;

// Status colors are reserved for semantic state only, not decoration.
export const statusTokens = {
  ok: "#00E5FF",
  warning: "#00B4CC",
  critical: "#80F2FF",
  info: "#00B4CC",
} as const;

export const colorTokens = {
  surface: surfaceTokens,
  status: statusTokens,
} as const;

export type SurfaceToken = keyof typeof surfaceTokens;
export type StatusToken = keyof typeof statusTokens;
