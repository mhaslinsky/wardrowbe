'use client';

import { useEffect, useState } from 'react';
import { useRouter, useSearchParams } from 'next/navigation';

/**
 * The page's query as the screen should read it. A change shows at once, though the router takes a
 * while to write it; an address this did not write (Back, a link) replaces what is held.
 */
export function useAddressQuery(complete: (query: string) => string) {
  const searchParams = useSearchParams();
  const router = useRouter();
  const address = searchParams.toString();
  const [held, setHeld] = useState(() => {
    const query = complete(address);
    return { seen: address, query, written: [query] };
  });
  if (held.seen !== address) {
    const own = held.written.indexOf(address);
    if (own >= 0) setHeld({ seen: address, query: held.query, written: held.written.slice(own + 1) });
    else {
      const query = complete(address);
      setHeld({ seen: address, query, written: [query] });
    }
  }

  useEffect(() => {
    if (held.query === address) return;
    router.replace(held.query ? `/dashboard/wardrobe?${held.query}` : '/dashboard/wardrobe', { scroll: false });
  }, [held.query, address, router]);

  const change = (edit: (params: URLSearchParams) => void) =>
    setHeld((before) => {
      const params = new URLSearchParams(before.query);
      edit(params);
      const query = params.toString();
      return query === before.query ? before : { ...before, query, written: [...before.written, query] };
    });

  return [held.query, change] as const;
}
