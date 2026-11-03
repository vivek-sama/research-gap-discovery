import { beforeEach, expect, it, vi } from 'vitest';

beforeEach(() => { vi.resetModules(); vi.unstubAllGlobals(); });

it('saves through the local JSON API with a per-session CSRF token', async () => {
  const fetch = vi.fn().mockResolvedValueOnce(new Response(JSON.stringify({ csrf_token: 'synthetic-local-session' })))
    .mockResolvedValueOnce(new Response(JSON.stringify({ status: 'draft_saved' })));
  vi.stubGlobal('fetch', fetch);
  const { request } = await import('./api');
  await request('/api/papers/synthetic/review/draft', { document: 'synthetic request' });
  expect(fetch.mock.calls[1][1].headers['X-Research-CSRF']).toBe('synthetic-local-session');
  expect(fetch.mock.calls[1][1].headers['Content-Type']).toBe('application/json');
});
it('preserves server validation messages without automatically retrying approval', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({ error: 'Approval requires one objective.' }), { status: 422 })));
  const { request } = await import('./api');
  await expect(request('/api/papers/synthetic')).rejects.toThrow('Approval requires one objective.');
});
it('handles a stopped local server without claiming that edits were saved', async () => {
  vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')));
  const { request } = await import('./api');
  await expect(request('/api/dashboard')).rejects.toThrow('Cannot reach the local application');
});
it('explains malformed server responses and revision conflicts', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValueOnce(new Response('not JSON'))
    .mockResolvedValueOnce(new Response(JSON.stringify({ error: 'A newer review was saved in another window.' }), { status: 409 })));
  const { request } = await import('./api');
  await expect(request('/api/dashboard')).rejects.toThrow('unreadable response');
  await expect(request('/api/papers/synthetic')).rejects.toMatchObject({ status: 409, message: 'A newer review was saved in another window.' });
});
