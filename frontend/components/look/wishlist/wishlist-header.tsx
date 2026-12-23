'use client';

import { useRef } from 'react';
import Link from 'next/link';
import { MoreHorizontal } from 'lucide-react';
import { useTranslations } from 'next-intl';
import { ScreenTitle } from '@/components/look/screen-title';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import { useItems } from '@/lib/hooks/use-items';
import { cn } from '@/lib/utils';

const ADD_HREF = '/dashboard/considering/import';
const WORD = 'flex min-h-11 min-w-11 items-center uppercase disabled:text-muted-foreground';

export function WishlistHeader({ count, passed, busy, onTogglePassed }: {
  count?: number;
  passed: boolean;
  busy: boolean;
  onTogglePassed: () => void;
}) {
  const t = useTranslations('wardrobe.considering');
  const nav = useTranslations('nav');
  const menu = useRef<HTMLButtonElement>(null);
  const closet = useItems({ is_archived: false }, 1, 1);

  return (
    <div>
      {/* The computer's top bar already leads to the closet. */}
      <ScreenTitle
        className="gap-x-4 lg:items-end lg:[&>a]:hidden lg:pb-5 lg:[&_h1]:text-display lg:[&_sup]:-top-6"
        titles={[
          { label: nav('closet'), count: closet.data?.total, href: '/dashboard/wardrobe' },
          { label: t('title'), count },
        ]}
        action={
          <>
            <div className="hidden gap-7 lg:flex">
              <button type="button" aria-pressed={passed} disabled={busy} onClick={onTogglePassed}
                className={cn(WORD, passed && 'text-highlight')}>
                {t('passed')}
              </button>
              <Link href={ADD_HREF} className={WORD}>{t('add')}</Link>
            </div>
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <button ref={menu} type="button" aria-label={t('menu')} className="-mr-3 flex h-11 w-11 items-center justify-center lg:hidden">
                  <MoreHorizontal aria-hidden className="h-5 w-5" />
                </button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end">
                <DropdownMenuItem asChild className="min-h-11"><Link href={ADD_HREF}>{t('add')}</Link></DropdownMenuItem>
                <DropdownMenuItem className="min-h-11" disabled={busy} onSelect={onTogglePassed}>
                  {passed ? t('title') : t('passed')}
                </DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
          </>
        }
      />
      {passed && (
        <button type="button" aria-pressed disabled={busy} onClick={() => { menu.current?.focus(); onTogglePassed(); }}
          className={cn(WORD, 'text-label font-bold text-highlight lg:hidden')}>
          {t('passed')}
        </button>
      )}
    </div>
  );
}
