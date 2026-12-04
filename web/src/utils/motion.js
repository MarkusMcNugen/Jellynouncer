/** Whether the system asks for reduced motion; false where the browser cannot say. */
export const prefersReducedMotion = (win = window) =>
  Boolean(win.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches);
