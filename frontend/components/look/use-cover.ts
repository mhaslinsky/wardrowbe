import { useEffect, useState, type RefObject } from 'react';

const PHONE = '(max-width: 1023.98px)';

export function usePhoneWidth(): boolean {
  const [phone, setPhone] = useState(false);
  useEffect(() => {
    const query = window.matchMedia?.(PHONE);
    if (!query) return;
    const read = () => setPhone(query.matches);
    read();
    query.addEventListener('change', read);
    return () => query.removeEventListener('change', read);
  }, []);
  return phone;
}

/** Everything beside an element and its ancestors, announcements aside. */
function behind(element: Element | null): Element[] {
  const others: Element[] = [];
  for (let node = element; node && node !== document.body; node = node.parentElement) {
    for (const other of Array.from(node.parentElement?.children ?? [])) {
      if (other !== node && !other.matches('[aria-live]')) others.push(other);
    }
  }
  return others;
}

/**
 * Puts what is covered out of reach of keyboard and screen reader: everything behind an element
 * that fills the screen, or what a selector names, for a sheet that leaves some of the page in use.
 * Dialogs opened later are added afterwards, so they are not touched.
 */
export function useCover(cover: RefObject<HTMLElement> | string, active: boolean) {
  useEffect(() => {
    if (!active) return;
    const found = typeof cover === 'string' ? Array.from(document.querySelectorAll(cover)) : behind(cover.current);
    const covered = found.filter((element) => !element.hasAttribute('inert'));
    covered.forEach((element) => element.setAttribute('inert', ''));
    return () => covered.forEach((element) => element.removeAttribute('inert'));
  }, [cover, active]);
}
