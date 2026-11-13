import { useCallback, useEffect, useState } from 'react';
import { request } from './api';

export function useResource<T>(path: string, refresh = 0) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);
  const [version, setVersion] = useState(0);
  const reload = useCallback(() => setVersion(v => v + 1), []);
  useEffect(() => {
    const abort = new AbortController();
    setError(''); setLoading(true);
    request<T>(path, undefined, abort.signal).then(value => { if (!abort.signal.aborted) setData(value); }).catch(error => {
      if (!abort.signal.aborted) setError(error instanceof Error ? error.message : 'Saved research could not be loaded.');
    }).finally(() => { if (!abort.signal.aborted) setLoading(false); });
    return () => abort.abort();
  }, [path, refresh, version]);
  return { data, loading, error, reload };
}
