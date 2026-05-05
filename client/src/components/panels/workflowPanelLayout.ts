export interface StepWindow {
  start: number;
  end: number;
  hiddenAbove: number;
  hiddenBelow: number;
}

export function computeStepWindow(
  totalSteps: number,
  activeStep: number,
  windowSize = 5,
): StepWindow {
  if (totalSteps <= 0) {
    return { start: 0, end: 0, hiddenAbove: 0, hiddenBelow: 0 };
  }

  const size = Math.max(1, Math.min(windowSize, totalSteps));
  const clampedActive = Math.min(Math.max(activeStep, 1), totalSteps);
  const before = Math.floor(size / 2);
  let start = clampedActive - before;
  let end = start + size - 1;

  if (start < 1) {
    start = 1;
    end = size;
  }

  if (end > totalSteps) {
    end = totalSteps;
    start = totalSteps - size + 1;
  }

  return {
    start,
    end,
    hiddenAbove: start - 1,
    hiddenBelow: totalSteps - end,
  };
}
