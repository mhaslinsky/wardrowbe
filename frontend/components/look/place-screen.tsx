'use client';

import Link from 'next/link';
import { ArrowLeft } from 'lucide-react';
import { useTranslations } from 'next-intl';
import { ScreenTitle } from '@/components/look/screen-title';
import { places } from '@/lib/places';
import { cn } from '@/lib/utils';

/** A page that More leads to: what to fill in first, and on a computer the results beside it. */
export function PlaceScreen({ place, title, form, children }: {
  /** Its id in lib/places. */
  place: string;
  title: string;
  form: React.ReactNode;
  children: React.ReactNode;
}) {
  const nav = useTranslations('nav');
  const { href } = places().find(({ id }) => id === 'more')!;
  const inTopBar = places().some(({ id, group }) => id === place && group === 'top');

  return (
    <div className="space-y-4">
      <div className="flex min-h-11 items-center">
        <Link
          href={href}
          aria-label={nav('backToMore')}
          className={cn('-ml-3 flex h-11 w-11 shrink-0 items-center justify-center', inTopBar && 'lg:hidden')}
        >
          <ArrowLeft aria-hidden="true" className="h-5 w-5" />
        </Link>
        <ScreenTitle titles={[{ label: title }]} />
      </div>
      <div className="grid gap-8 lg:grid-cols-[320px_minmax(0,1fr)] lg:items-start lg:gap-10">
        <div className="min-w-0 lg:sticky lg:top-24">{form}</div>
        <div className="min-w-0 space-y-10">{children}</div>
      </div>
    </div>
  );
}
