'use client';

import { useCallback, useEffect, useState } from 'react';
import { useSearchParams } from 'next/navigation';

const written = () => new URLSearchParams(window.location.search).toString();

/**
 * The page's query. A change is written to the address at once, never through the router: a write
 * still on its way after Back would land on the earlier history entry.
 */
export function useAddressQuery(path: string, complete: (query: string) => string) {
  const onPage = useCallback(() => window.location.pathname === path, [path]);
  const url = useCallback((query: string) => (query ? `${path}?${query}` : path), [path]);
  const address = useSearchParams().toString();
  const [query, setQuery] = useState(() => complete(address));

  // The router reports late, so its report only says when to read the window's address again.
  useEffect(() => {
    const read = () => {
      if (!onPage()) return;
      const now = written();
      const full = complete(now);
      // The router's own state is carried over: on the first mount it is not listening yet.
      if (full !== now) window.history.replaceState({ ...window.history.state }, '', url(full));
      setQuery(full);
    };
    read();
    window.addEventListener('popstate', read);
    return () => window.removeEventListener('popstate', read);
  }, [address, complete, onPage, url]);

  const change = (edit: (params: URLSearchParams) => void) => {
    const before = onPage() ? complete(written()) : query;
    const params = new URLSearchParams(before);
    edit(params);
    const next = params.toString();
    if (next === before) return;
    // Without the router's state in it, so that its hooks hear of the new address.
    if (onPage()) window.history.replaceState({ closetEntry: window.history.state?.closetEntry }, '', url(next));
    setQuery(next);
  };

  return [query, change] as const;
}
