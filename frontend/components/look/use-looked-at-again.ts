import { useEffect, useState } from 'react';

/** Draws the page again when it is looked at again, so that it moves to a new day. */
export function useLookedAtAgain() {
  const [, setLooks] = useState(0);
  useEffect(() => {
    const look = () => { if (document.visibilityState === 'visible') setLooks((looks) => looks + 1); };
    document.addEventListener('visibilitychange', look);
    window.addEventListener('focus', look);
    return () => {
      document.removeEventListener('visibilitychange', look);
      window.removeEventListener('focus', look);
    };
  }, []);
}
