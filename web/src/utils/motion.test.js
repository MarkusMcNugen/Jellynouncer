import { describe, expect, it } from 'vitest';
import { prefersReducedMotion } from './motion';

const windowWith = (reduce) => ({
  matchMedia: (query) => ({ matches: reduce && query === '(prefers-reduced-motion: reduce)' }),
});

describe('prefersReducedMotion', () => {
  it('is true when the system asks for reduced motion', () => {
    expect(prefersReducedMotion(windowWith(true))).toBe(true);
  });

  it('is false when it does not', () => {
    expect(prefersReducedMotion(windowWith(false))).toBe(false);
  });

  it('is false where the browser cannot say', () => {
    expect(prefersReducedMotion({})).toBe(false);
  });
});
