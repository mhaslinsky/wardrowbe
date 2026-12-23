'use client';

import Link from 'next/link';
import { useTranslations } from 'next-intl';
import { ChevronRight, LogOut } from 'lucide-react';
import { LocaleSwitcher } from '@/components/locale-switcher';
import { ScreenTitle } from '@/components/look/screen-title';
import { Avatar, AvatarFallback, AvatarImage } from '@/components/ui/avatar';
import { useAuth } from '@/lib/hooks/use-auth';
import { useSignOut } from '@/lib/hooks/use-sign-out';
import { morePlaces } from '@/lib/places';

const ROW = 'flex min-h-12 w-full items-center justify-between gap-3 border-b text-text';

function initials(name: string) {
  return name.split(' ').map((word) => word[0]).join('').toUpperCase().slice(0, 2);
}

export default function MorePage() {
  const t = useTranslations('nav');
  const { user } = useAuth();
  const signOut = useSignOut();
  const name = user?.display_name || t('userFallback');

  return (
    <div className="mx-auto max-w-xl space-y-4">
      <ScreenTitle titles={[{ label: t('more') }]} />

      <div className="flex min-h-12 items-center gap-3">
        <Avatar className="h-10 w-10">
          <AvatarImage src={user?.avatar_url || ''} alt="" />
          <AvatarFallback>{user?.display_name ? initials(user.display_name) : '?'}</AvatarFallback>
        </Avatar>
        <span className="min-w-0 break-words text-text font-semibold">{name}</span>
      </div>

      <ul className="border-t">
        {morePlaces().map((place) => (
          <li key={place.id}>
            <Link href={place.href} className={ROW}>
              <span>{t(place.messageKey)}</span>
              <ChevronRight aria-hidden="true" className="h-4 w-4 shrink-0 text-muted-foreground" />
            </Link>
          </li>
        ))}
        <li className={ROW}>
          <span>{t('language')}</span>
          <LocaleSwitcher />
        </li>
        <li>
          <button type="button" className={ROW} onClick={signOut}>
            <span>{t('signOut')}</span>
            <LogOut aria-hidden="true" className="h-4 w-4 shrink-0 text-muted-foreground" />
          </button>
        </li>
      </ul>
    </div>
  );
}
