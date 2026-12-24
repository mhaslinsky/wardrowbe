import { useEffect, useState } from 'react';

/** The search words, once typing rests. */
export function useRested(words: string) {
  const [rested, setRested] = useState(words);
  useEffect(() => {
    const timer = setTimeout(() => setRested(words), 300);
    return () => clearTimeout(timer);
  }, [words]);
  return rested;
}
