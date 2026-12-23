'use client';

import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { useTranslations } from 'next-intl';
import { currentPlace, topPlaces } from '@/lib/places';
import { cn } from '@/lib/utils';

export function TopNav() {
  const pathname = usePathname();
  const current = currentPlace(pathname, 'top');
  const t = useTranslations('nav');
  const common = useTranslations('common');

  // Already on the closet, following the link would add a Back step to the same screen.
  const search = (event: React.MouseEvent) => {
    // A modified click opens a tab or window, which is the browser's to do.
    const modified = event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey;
    if (modified || pathname !== '/dashboard/wardrobe') return;
    event.preventDefault();
    const box = document.getElementById('closet-search');
    if (box) box.focus();
    // The closet's box is not there until it is opened.
    else window.dispatchEvent(new Event('closet-search'));
  };

  return (
    <header className="sticky top-0 z-40 hidden h-[calc(4rem+env(safe-area-inset-top))] pt-[env(safe-area-inset-top)] items-center gap-8 bg-background px-6 lg:flex xl:px-10">
      <Link
        href="/dashboard"
        className="flex min-h-11 items-center font-title text-text font-semibold uppercase tracking-[0.2em] xl:mr-6"
      >
        {t('brandName')}
      </Link>
      <nav aria-label={t('main')} className="min-w-0">
        <ul className="flex gap-5 xl:gap-8">
          {topPlaces().map((place) => (
            <li key={place.id}>
              <Link
                href={place.href}
                aria-current={place.id === current ? 'page' : undefined}
                className={cn(
                  'flex min-h-11 items-center font-title text-label uppercase',
                  place.id === current ? 'font-bold text-highlight' : 'text-muted-foreground hover:text-foreground',
                )}
              >
                <span className={cn('border-b-2 pb-[3px] pt-1', place.id === current ? 'border-current' : 'border-transparent')}>
                  {t(place.messageKey)}
                </span>
              </Link>
            </li>
          ))}
        </ul>
      </nav>
      <Link href="/dashboard/wardrobe?find=1" onClick={search} className="ml-auto flex min-h-11 items-center font-title text-label uppercase">
        {common('search')}
      </Link>
    </header>
  );
}
