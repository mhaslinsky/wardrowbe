import { useEffect } from 'react';

/** Puts what a sheet covers out of reach of keyboard and screen reader while it is open. */
export function useInert(active: boolean, selector: string) {
  useEffect(() => {
    if (!active) return;
    const covered = Array.from(document.querySelectorAll(selector)).filter((element) => !element.hasAttribute('inert'));
    covered.forEach((element) => element.setAttribute('inert', ''));
    return () => covered.forEach((element) => element.removeAttribute('inert'));
  }, [active, selector]);
}
