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

/**
 * Puts everything behind a screen-covering element out of reach of keyboard and screen reader.
 * Announcements stay, and dialogs opened later are added after it, so they are not touched.
 */
export function useCover(cover: RefObject<HTMLElement>, active: boolean) {
  useEffect(() => {
    if (!active) return;
    const covered: Element[] = [];
    for (let node: Element | null = cover.current; node && node !== document.body; node = node.parentElement) {
      for (const other of Array.from(node.parentElement?.children ?? [])) {
        if (other === node || other.hasAttribute('inert') || other.matches('[aria-live]')) continue;
        other.setAttribute('inert', '');
        covered.push(other);
      }
    }
    return () => covered.forEach((element) => element.removeAttribute('inert'));
  }, [cover, active]);
}
