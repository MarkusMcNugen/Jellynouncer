// @vitest-environment jsdom
// The sign-in setup window: a first account turns sign-in on and keeps this browser signed in; with an account
// already there, sign-in comes back on with the webhook key setting kept and this browser's session ended.
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { AxiosError } from 'axios';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';

vi.mock('react-hot-toast', () => ({ default: { error: vi.fn(), success: vi.fn() } }));
vi.mock('../services/logger', () => ({ default: { debug: vi.fn(), info: vi.fn(), warn: vi.fn(), error: vi.fn() } }));
vi.mock('./FontAwesomeIcon', () => ({ Icon: () => null, IconDuotone: () => null }));

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

let api;
let useAuthStore;
let AuthSetup;
let toast;
let container;
let root;

beforeAll(async () => {
  ({ default: api } = await import('../services/api.js'));
  ({ useAuthStore } = await import('../stores/authStore.js'));
  ({ default: AuthSetup } = await import('./AuthSetup.jsx'));
  ({ default: toast } = await import('react-hot-toast'));
});

afterEach(async () => {
  await act(async () => root.unmount());
  container.remove();
  clearTimeout(useAuthStore.getState().refreshTimer);
  useAuthStore.setState({
    user: null, accessToken: null, refreshToken: null, isAuthenticated: false, authRequired: false, refreshTimer: null
  });
  vi.clearAllMocks();
});

// Serves each request from `routes`, keyed by method and path, and records it
function serve(routes) {
  const requests = [];
  api.defaults.adapter = async (config) => {
    const method = config.method.toUpperCase();
    requests.push({ method, url: config.url, params: config.params, data: config.data ? JSON.parse(config.data) : null });
    const route = routes[`${method} ${config.url}`];
    if (!route) {
      throw new AxiosError(`No route for ${method} ${config.url}`, 'ERR_BAD_REQUEST', config);
    }
    return { data: route(config), status: 200, statusText: 'OK', headers: {}, config, request: {} };
  };
  return requests;
}

// Renders the window and lets its status request finish
async function render(element) {
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
  await act(async () => root.render(element));
  await settle();
}

async function settle() {
  await act(async () => new Promise((resolve) => setTimeout(resolve, 0)));
}

const button = (text) => [...container.querySelectorAll('button')].find((b) => b.textContent.trim() === text);

async function click(text) {
  await act(async () => button(text).click());
  await settle();
}

async function type(id, value) {
  const input = container.querySelector(`#${id}`);
  const setValue = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
  await act(async () => {
    setValue.call(input, value);
    input.dispatchEvent(new Event('input', { bubbles: true }));
  });
}

async function submit() {
  await act(async () => container.querySelector('form').dispatchEvent(new Event('submit', { bubbles: true, cancelable: true })));
  await settle();
}

const TOKENS = { message: 'created', access_token: 'access', refresh_token: 'refresh', expires_in: 3600, token_type: 'bearer' };

describe('sign-in setup window', () => {
  it('creates the first account, keeps this browser signed in, and finishes on Done', async () => {
    const requests = serve({
      'GET /api/auth/status': () => ({ auth_enabled: false, require_webhook_auth: false, has_admin: false }),
      'POST /api/auth/setup': () => TOKENS,
    });
    const onComplete = vi.fn();
    await render(<AuthSetup onClose={vi.fn()} onComplete={onComplete} />);
    expect(container.textContent).toContain('Sign-in turns on as soon as the account exists');

    await click('Next');
    await type('setup-username', 'owner');
    await type('setup-password', 'long enough');
    await type('setup-confirm', 'not the same');
    await submit();
    expect(toast.error).toHaveBeenCalledWith('The passwords do not match');
    expect(requests.map((r) => r.url)).toEqual(['/api/auth/status']);

    await type('setup-confirm', 'long enough');
    await submit();
    expect(requests.map((r) => `${r.method} ${r.url}`)).toEqual(['GET /api/auth/status', 'POST /api/auth/setup']);
    expect(requests[1].data).toEqual({ username: 'owner', password: 'long enough', email: '' });
    expect(useAuthStore.getState()).toMatchObject({ isAuthenticated: true, authRequired: true, accessToken: 'access' });
    expect(container.textContent).toContain('You are signed in as owner.');
    expect(button('Back')).toBeUndefined();

    await click('Done');
    expect(onComplete).toHaveBeenCalledOnce();
  });

  it('refuses a password shorter than 8 characters before sending it', async () => {
    const requests = serve({
      'GET /api/auth/status': () => ({ auth_enabled: false, require_webhook_auth: false, has_admin: false }),
    });
    await render(<AuthSetup onClose={vi.fn()} />);
    await click('Next');
    await type('setup-username', 'owner');
    await type('setup-password', 'short');
    await type('setup-confirm', 'short');
    await submit();
    expect(toast.error).toHaveBeenCalledWith('The password needs at least 8 characters');
    expect(requests).toHaveLength(1);
  });

  it('turns sign-in back on for an existing account, keeping the webhook key setting', async () => {
    const requests = serve({
      'GET /api/auth/status': () => ({ auth_enabled: false, require_webhook_auth: true, has_admin: true }),
      'PUT /api/auth/settings': (config) => ({ message: 'updated', ...config.params }),
    });
    useAuthStore.setState({ isAuthenticated: true, authRequired: false });
    await render(<AuthSetup onClose={vi.fn()} />);
    expect(container.textContent).toContain('An account already exists.');
    expect(container.querySelector('form')).toBeNull();

    await click('Turn on sign-in');
    expect(requests.map((r) => `${r.method} ${r.url}`)).toEqual(['GET /api/auth/status', 'PUT /api/auth/settings']);
    expect(requests[1].params).toEqual({ auth_enabled: true, require_webhook_auth: true });
    expect(useAuthStore.getState()).toMatchObject({ authRequired: true, isAuthenticated: false });
    expect(toast.success).toHaveBeenCalledWith('Sign-in is on');
  });

  it('sets a new password for the existing account while sign-in is off', async () => {
    const requests = serve({
      'GET /api/auth/status': () => ({ auth_enabled: false, require_webhook_auth: false, has_admin: true, username: 'owner' }),
      'POST /api/auth/reset-password': () => ({ username: 'owner' }),
    });
    await render(<AuthSetup onClose={vi.fn()} />);
    expect(container.textContent).toContain('An account already exists: owner.');

    await click('Set a new password');
    await type('reset-password', 'brand-new-1');
    await type('reset-confirm', 'brand-new-1');
    await submit();

    expect(requests.map((r) => `${r.method} ${r.url}`)).toEqual(['GET /api/auth/status', 'POST /api/auth/reset-password']);
    expect(requests[1].data).toEqual({ new_password: 'brand-new-1' });
    expect(toast.success).toHaveBeenCalledWith('The password of owner is set');
    expect(button('Turn on sign-in')).toBeDefined();
  });

  it('offers nothing to submit when the sign-in status cannot be read', async () => {
    api.defaults.adapter = async (config) => {
      throw new AxiosError('Network Error', 'ERR_NETWORK', config);
    };
    await render(<AuthSetup onClose={vi.fn()} />);
    expect(container.textContent).toContain('The sign-in status could not be read');
    expect(container.querySelector('form')).toBeNull();
    expect(button('Next')).toBeUndefined();
    expect(button('Turn on sign-in')).toBeUndefined();
  });
});
