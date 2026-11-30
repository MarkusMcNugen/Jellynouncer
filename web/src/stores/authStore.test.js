// A failed auth status check grants no session.
import { AxiosError } from 'axios';
import { beforeAll, describe, expect, it, vi } from 'vitest';

vi.mock('react-hot-toast', () => ({ default: { error: vi.fn() } }));
vi.mock('../services/logger', () => ({ default: { debug: vi.fn(), info: vi.fn(), warn: vi.fn(), error: vi.fn() } }));

let api;
let useAuthStore;

beforeAll(async () => {
  ({ default: api } = await import('../services/api.js'));
  ({ useAuthStore } = await import('./authStore.js'));
});

describe('auth store', () => {
  it('grants nothing when the auth status cannot be read', async () => {
    api.defaults.adapter = async (config) => {
      throw new AxiosError('Network Error', 'ERR_NETWORK', config);
    };
    useAuthStore.setState({ isAuthenticated: true, authRequired: true });

    expect(await useAuthStore.getState().checkAuth()).toBe(false);
    expect(useAuthStore.getState().isAuthenticated).toBe(false);
    expect(useAuthStore.getState().authRequired).toBe(true);
  });
});
