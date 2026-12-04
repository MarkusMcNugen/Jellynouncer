// @vitest-environment jsdom
// The sign-in page shows the server's reason when a sign-in is refused, and stores the token pair when it is not.
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { MemoryRouter } from 'react-router-dom';
import { AxiosError } from 'axios';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';

vi.mock('react-hot-toast', () => ({ default: { error: vi.fn(), success: vi.fn() } }));
vi.mock('../services/logger', () => ({ default: { debug: vi.fn(), info: vi.fn(), warn: vi.fn(), error: vi.fn() } }));
vi.mock('../components/FontAwesomeIcon', () => ({ IconDuotone: () => null, IconLight: () => null }));

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

let api;
let useAuthStore;
let Login;
let container;
let root;

beforeAll(async () => {
  ({ default: api } = await import('../services/api.js'));
  ({ useAuthStore } = await import('../stores/authStore.js'));
  ({ default: Login } = await import('./Login.jsx'));
});

afterEach(async () => {
  await act(async () => root.unmount());
  container.remove();
  clearTimeout(useAuthStore.getState().refreshTimer);
  useAuthStore.setState({ user: null, accessToken: null, refreshToken: null, isAuthenticated: false, refreshTimer: null });
});

// Serves the sign-in request with the given status and body
function serveSignIn(status, data) {
  api.defaults.adapter = async (config) => {
    const response = { data, status, statusText: String(status), headers: {}, config, request: {} };
    if (status >= 400) {
      throw new AxiosError(`Request failed with status code ${status}`, 'ERR_BAD_REQUEST', config, {}, response);
    }
    return response;
  };
}

async function signIn(username, password) {
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
  await act(async () => root.render(<MemoryRouter><Login /></MemoryRouter>));
  const setValue = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
  await act(async () => {
    for (const [id, value] of [['username', username], ['password', password]]) {
      const input = container.querySelector(`#${id}`);
      setValue.call(input, value);
      input.dispatchEvent(new Event('input', { bubbles: true }));
    }
  });
  await act(async () => container.querySelector('form').dispatchEvent(new Event('submit', { bubbles: true, cancelable: true })));
  await act(async () => new Promise((resolve) => setTimeout(resolve, 0)));
}

describe('sign-in page', () => {
  it('shows why a wrong password was refused', async () => {
    serveSignIn(401, { detail: 'Wrong username or password' });
    await signIn('tester', 'not-the-password');

    expect(container.textContent).toContain('Could not sign in');
    expect(container.textContent).toContain('Wrong username or password');
    expect(useAuthStore.getState().isAuthenticated).toBe(false);
  });

  it('shows the wait when too many attempts were made', async () => {
    serveSignIn(429, { detail: 'Too many requests. Try again in 60 seconds.', retry_after: 60 });
    await signIn('tester', 'not-the-password');

    expect(container.textContent).toContain('Too many requests. Try again in 60 seconds.');
  });

  it('stores the token pair and shows no error when the password is right', async () => {
    serveSignIn(200, { access_token: 'access', refresh_token: 'refresh', expires_in: 3600, token_type: 'bearer' });
    await signIn('tester', 'test-password-1');

    expect(useAuthStore.getState()).toMatchObject({ isAuthenticated: true, accessToken: 'access' });
    expect(container.textContent).not.toContain('Could not sign in');
  });
});
