export const IDLE_AUTO_ROTATE_RADIANS_PER_FRAME = 0.002;

export interface IdleAutoRotateState {
  isWorkflowActive: boolean;
}

export function shouldAutoRotateIdleScene(state: IdleAutoRotateState): boolean {
  return !state.isWorkflowActive;
}
