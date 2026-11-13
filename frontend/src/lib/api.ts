let token: string | null = null;
export class ApiError extends Error {
  constructor(message: string, public status: number) { super(message); }
}

export async function request<T>(path: string, body?: unknown, signal?: AbortSignal): Promise<T> {
  if (body !== undefined && !token) {
    const session = await request<{ csrf_token: string }>('/api/session');
    token = session.csrf_token;
  }
  let response: Response;
  try {
    response = await fetch(path, {
      method: body === undefined ? 'GET' : 'POST', signal,
      headers: body === undefined ? {} : { 'Content-Type': 'application/json', 'X-Research-CSRF': token! },
      ...(body === undefined ? {} : { body: JSON.stringify(body) }),
    });
  } catch (error) {
    if (error instanceof Error && error.name === 'AbortError') throw error;
    throw new ApiError('Cannot reach the local application. Keep this window open, restart start-dashboard.cmd, then try again.', 0);
  }
  let value: T & { error?: string };
  try { value = await response.json(); }
  catch { throw new ApiError('The local application returned an unreadable response. Refresh and try again.', response.status); }
  if (!response.ok) {
    if (response.status === 403) token = null;
    throw new ApiError(value.error || 'The request could not be completed. Please try again.', response.status);
  }
  if (path === '/api/session') token = (value as unknown as { csrf_token: string }).csrf_token;
  return value;
}
