import { expect, type APIRequestContext } from '@playwright/test';

export async function resetFixture(request: APIRequestContext) {
  const session = await request.get('/api/session').then(r => r.json());
  expect(session.source.kind).toBe('synthetic');
  expect(session.source.label).toBe('Synthetic browser fixture');
  const response = await request.post('/__fixture_reset', { data: {}, headers: { Origin: 'http://127.0.0.1:8766', 'X-Research-CSRF': session.csrf_token } });
  expect(response.ok()).toBe(true);
}
