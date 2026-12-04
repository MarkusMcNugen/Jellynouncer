// A failed auth status check grants no session, and whether the signed-in account may change things follows what
// the server says for its token: a view-only account may only look, and while sign-in is off anyone may.
import { AxiosError } from 'axios';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';

vi.mock('react-hot-toast', () => ({ default: { error: vi.fn() } }));
vi.mock('../services/logger', () => ({ default: { debug: vi.fn(), info: vi.fn(), warn: vi.fn(), error: vi.fn() } }));

let api;
let useAuthStore;

beforeAll(async () => {
  ({ default: api } = await import('../services/api.js'));
  ({ useAuthStore } = await import('./authStore.js'));
});

// Answers each request with the data its path is given here, as the server would
function answering(byPath) {
  api.defaults.adapter = async (config) => ({
    data: byPath[config.url] ?? {}, status: 200, statusText: 'OK', headers: {}, config,
  });
}

describe('auth store', () => {
  afterEach(() => {
    useAuthStore.getState().logout();
  });

  it('grants nothing when the auth status cannot be read', async () => {
    api.defaults.adapter = async (config) => {
      throw new AxiosError('Network Error', 'ERR_NETWORK', config);
    };
    useAuthStore.setState({ isAuthenticated: true, authRequired: true });

    expect(await useAuthStore.getState().checkAuth()).toBe(false);
    expect(useAuthStore.getState().isAuthenticated).toBe(false);
    expect(useAuthStore.getState().authRequired).toBe(true);
  });

  it('follows the server on whether the account may change things', async () => {
    answering({ '/api/auth/status': { auth_enabled: true, can_change: false } });
    useAuthStore.setState({ canChange: true });

    await useAuthStore.getState().checkAuth();

    expect(useAuthStore.getState().canChange).toBe(false);
  });

  it('lets anyone change things while sign-in is off', async () => {
    answering({ '/api/auth/status': { auth_enabled: false, can_change: true } });
    useAuthStore.setState({ canChange: false });

    await useAuthStore.getState().checkAuth();

    expect(useAuthStore.getState().canChange).toBe(true);
  });

  it('learns the role on signing in', async () => {
    answering({
      '/api/auth/login': { access_token: 'access', refresh_token: 'refresh', expires_in: 900 },
      '/api/auth/status': { auth_enabled: true, can_change: false },
    });
    useAuthStore.setState({ canChange: true });

    await useAuthStore.getState().login('viewer', 'password-1234');

    expect(useAuthStore.getState().canChange).toBe(false);
  });
});
