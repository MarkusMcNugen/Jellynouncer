// @vitest-environment jsdom
// The Accounts section: it lists every account with its kind, adds one of the chosen kind, removes one only after a
// second press, and shows the server's reason when it refuses, such as for the last admin.
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { AxiosError } from 'axios';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';

vi.mock('react-hot-toast', () => ({ default: { error: vi.fn(), success: vi.fn() } }));
vi.mock('../services/logger', () => ({ default: { debug: vi.fn(), info: vi.fn(), warn: vi.fn(), error: vi.fn() } }));

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

let api;
let Accounts;
let container;
let root;

beforeAll(async () => {
  ({ default: api } = await import('../services/api.js'));
  ({ default: Accounts } = await import('./Accounts.jsx'));
});

afterEach(async () => {
  await act(async () => root.unmount());
  container.remove();
});

const OWNER = { id: 1, username: 'owner', is_admin: true };
const VIEWER = { id: 2, username: 'viewer', is_admin: false };

// Serves each request from `routes`, keyed by method and path, and records it; a route may throw to refuse
function serve(routes) {
  const requests = [];
  api.defaults.adapter = async (config) => {
    const method = config.method.toUpperCase();
    requests.push({ method, url: config.url, data: config.data ? JSON.parse(config.data) : null });
    const route = routes[`${method} ${config.url}`];
    if (!route) {
      throw new AxiosError(`No route for ${method} ${config.url}`, 'ERR_BAD_REQUEST', config);
    }
    return { data: route(config), status: 200, statusText: 'OK', headers: {}, config, request: {} };
  };
  return requests;
}

const settle = () => act(async () => {
  await new Promise((resolve) => setTimeout(resolve, 0));
});

async function render() {
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
  await act(async () => root.render(<Accounts />));
  await settle();
}

// Sets a field's value as typing would, so React sees the change
function enter(field, value) {
  Object.getOwnPropertyDescriptor(Object.getPrototypeOf(field), 'value').set.call(field, value);
  field.dispatchEvent(new Event(field.tagName === 'SELECT' ? 'change' : 'input', { bubbles: true }));
}

const button = (text) => [...container.querySelectorAll('button')].find((b) => b.textContent.trim() === text);

describe('the Accounts section', () => {
  it('lists every account with its kind', async () => {
    serve({ 'GET /api/auth/accounts': () => ({ accounts: [OWNER, VIEWER] }) });

    await render();

    expect([...container.querySelectorAll('li')].map((item) => item.textContent))
      .toEqual(['ownerAdminRemove', 'viewerView onlyRemove']);
  });

  it('adds an account of the chosen kind and lists it', async () => {
    let listed = [OWNER];
    const requests = serve({
      'GET /api/auth/accounts': () => ({ accounts: listed }),
      'POST /api/auth/register': () => {
        listed = [OWNER, { id: 3, username: 'second', is_admin: true }];
        return { user_id: 3, is_admin: true };
      },
    });
    await render();
    const [name, password] = container.querySelectorAll('input');

    await act(async () => {
      enter(name, 'second');
      enter(password, 'password-1234');
      enter(container.querySelector('select'), 'admin');
    });
    await act(async () => button('Add the account').click());
    await settle();

    expect(requests.find((r) => r.method === 'POST').data)
      .toEqual({ username: 'second', password: 'password-1234', is_admin: true });
    expect(container.textContent).toContain('second');
  });

  it('removes an account only after the second press', async () => {
    const requests = serve({
      'GET /api/auth/accounts': () => ({ accounts: [OWNER, VIEWER] }),
      'DELETE /api/auth/accounts/2': () => ({ removed: 2 }),
    });
    await render();

    await act(async () => container.querySelectorAll('li')[1].querySelector('button').click());
    expect(requests.some((r) => r.method === 'DELETE')).toBe(false);
    await act(async () => button('Remove viewer').click());
    await settle();

    expect(requests.filter((r) => r.method === 'DELETE').map((r) => r.url)).toEqual(['/api/auth/accounts/2']);
  });

  it('shows the reason the server refuses', async () => {
    serve({
      'GET /api/auth/accounts': () => ({ accounts: [OWNER] }),
      'DELETE /api/auth/accounts/1': (config) => {
        throw new AxiosError('Conflict', 'ERR_BAD_REQUEST', config, null, {
          status: 409, statusText: 'Conflict', headers: {}, config,
          data: { detail: 'The last admin account cannot be removed' },
        });
      },
    });
    await render();

    await act(async () => button('Remove').click());
    await act(async () => button('Remove owner').click());
    await settle();

    expect(container.textContent).toContain('The last admin account cannot be removed');
  });
});
