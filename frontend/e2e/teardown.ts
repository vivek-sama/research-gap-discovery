export default async function teardown() {
  // Windows shell process trees can outlive the test runner. Stop only the
  // authenticated, temporary fixture server; production has no such endpoint.
  const origin = 'http://127.0.0.1:8766';
  try {
    const session = await fetch(origin + '/api/session', { signal: AbortSignal.timeout(3000) }).then(r => r.json());
    if (session.source.label !== 'Synthetic browser fixture' || session.source.kind !== 'synthetic') return;
    await fetch(origin + '/__fixture_shutdown', { method: 'POST', signal: AbortSignal.timeout(3000),
      headers: { Origin: origin, 'Content-Type': 'application/json', 'X-Research-CSRF': session.csrf_token }, body: '{}' });
  } catch { /* Already stopped, or initialization failed. */ }
}
