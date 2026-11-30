// The API client sends the signed-in user's token, renews the session once for requests refused together,
// never renews on the session endpoints themselves, and sends arrays the way FastAPI reads them.
import { AxiosError } from 'axios';
import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('react-hot-toast', () => ({ default: { error: vi.fn() } }));
vi.mock('./logger', () => ({ default: { debug: vi.fn(), info: vi.fn(), warn: vi.fn(), error: vi.fn() } }));

let api;
let configureAuth;
let toast;
let sent;
let respond;

const ok = (config) => ({ data: { ok: true }, status: 200, statusText: 'OK', headers: {}, config, request: {} });

function refuse(config, status, data = { detail: 'Not authenticated' }) {
  const response = { data, status, statusText: String(status), headers: {}, config, request: {} };
  throw new AxiosError(`Request failed with status code ${status}`, 'ERR_BAD_REQUEST', config, {}, response);
}

beforeAll(async () => {
  ({ default: api, configureAuth } = await import('./api.js'));
  toast = (await import('react-hot-toast')).default;
  api.defaults.adapter = async (config) => {
    sent.push({ url: config.url, uri: api.getUri(config), authorization: config.headers.Authorization });
    return respond(config);
  };
});

beforeEach(() => {
  sent = [];
  respond = ok;
  toast.error.mockClear();
  configureAuth({ getAccessToken: () => null, renew: async () => false, end: () => {} });
});

describe('api client', () => {
  it('sends the access token with every request', async () => {
    configureAuth({ getAccessToken: () => 'access-1' });

    await api.get('/api/overview');

    expect(sent[0].authorization).toBe('Bearer access-1');
  });

  it('renews the session once for requests refused together and retries them with the new token', async () => {
    let token = 'expired';
    const renew = vi.fn(async () => {
      token = 'renewed';
      return true;
    });
    configureAuth({ getAccessToken: () => token, renew });
    respond = (config) => (config.headers.Authorization === 'Bearer renewed' ? ok(config) : refuse(config, 401));

    await Promise.all([api.get('/api/overview'), api.get('/api/health')]);

    expect(renew).toHaveBeenCalledTimes(1);
    expect(sent.filter(request => request.authorization === 'Bearer renewed').map(request => request.url).sort())
      .toEqual(['/api/health', '/api/overview']);
  });

  it('ends the session when renewal fails', async () => {
    const end = vi.fn();
    configureAuth({ getAccessToken: () => 'expired', renew: async () => false, end });
    respond = (config) => refuse(config, 401);

    await expect(api.get('/api/overview')).rejects.toThrow('401');

    expect(end).toHaveBeenCalledTimes(1);
  });

  it('never renews the session for a refused session endpoint', async () => {
    const renew = vi.fn(async () => true);
    configureAuth({ getAccessToken: () => 'expired', renew });
    respond = (config) => refuse(config, 401);

    await expect(api.post('/api/auth/refresh', { refresh_token: 'spent' })).rejects.toThrow('401');

    expect(renew).not.toHaveBeenCalled();
    expect(toast.error).not.toHaveBeenCalled();
  });

  it('sends an array as repeated keys', async () => {
    await api.post('/api/backup/restore/latest', null, { params: { components: ['config', 'database'] } });

    expect(sent[0].uri).toContain('components=config&components=database');
  });

  it('shows an error toast unless the request is quiet', async () => {
    respond = (config) => refuse(config, 422, { detail: [{ msg: 'cert_path is required' }, { msg: 'too short' }] });

    await expect(api.put('/api/config/full', {}, { quiet: true })).rejects.toThrow('422');
    expect(toast.error).not.toHaveBeenCalled();

    await expect(api.put('/api/config/full', {})).rejects.toThrow('422');
    expect(toast.error).toHaveBeenCalledWith('cert_path is required; too short');
  });
});
