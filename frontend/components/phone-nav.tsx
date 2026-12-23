'use client';

import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { useTranslations } from 'next-intl';
import { currentPlace, phonePlaces } from '@/lib/places';
import { cn } from '@/lib/utils';

export function PhoneNav() {
  const current = currentPlace(usePathname(), 'phone');
  const t = useTranslations('nav');

  return (
    <nav
      aria-label={t('main')}
      className="fixed inset-x-0 bottom-0 z-40 h-[var(--places)] bg-background pb-[env(safe-area-inset-bottom)] pl-[env(safe-area-inset-left)] pr-[env(safe-area-inset-right)] lg:hidden"
    >
      <ul className="flex h-full justify-between px-1.5 max-[389px]:px-0.5">
        {phonePlaces().map((place) => (
          <li key={place.id} className="flex min-w-0">
            <Link
              href={place.href}
              aria-current={place.id === current ? 'page' : undefined}
              className={cn(
                'flex min-w-11 items-center justify-center px-1.5 font-title text-label uppercase max-[389px]:px-0.5 max-[389px]:tracking-normal',
                place.id === current ? 'font-bold text-highlight' : 'text-muted-foreground',
              )}
            >
              <span className={cn('truncate border-b-2 pb-[3px] pt-1', place.id === current ? 'border-current' : 'border-transparent')}>
                {t(place.messageKey)}
              </span>
            </Link>
          </li>
        ))}
      </ul>
    </nav>
  );
}
