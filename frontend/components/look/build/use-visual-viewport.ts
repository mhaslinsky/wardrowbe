import { useEffect, useState } from 'react';

/** The part of the screen a phone's keyboard leaves uncovered. */
export function useVisualViewport(): { height: number; top: number } | null {
  const [area, setArea] = useState<{ height: number; top: number } | null>(null);
  useEffect(() => {
    const viewport = window.visualViewport;
    if (!viewport) return;
    const read = () => setArea({ height: viewport.height, top: viewport.offsetTop });
    read();
    viewport.addEventListener('resize', read);
    viewport.addEventListener('scroll', read);
    return () => {
      viewport.removeEventListener('resize', read);
      viewport.removeEventListener('scroll', read);
    };
  }, []);
  return area;
}
