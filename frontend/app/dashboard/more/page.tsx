'use client';

import Link from 'next/link';
import { useTranslations } from 'next-intl';
import { ChevronRight, LogOut } from 'lucide-react';
import { LocaleSwitcher } from '@/components/locale-switcher';
import { ScreenTitle } from '@/components/look/screen-title';
import { Avatar, AvatarFallback, AvatarImage } from '@/components/ui/avatar';
import { useAuth } from '@/lib/hooks/use-auth';
import { useScrollToHash } from '@/lib/hooks/use-scroll-to-hash';
import { useSignOut } from '@/lib/hooks/use-sign-out';
import { morePlaces, settingsPlaces, type Place } from '@/lib/places';

const ROW = 'flex min-h-12 w-full items-center justify-between gap-3 border-b text-text';
const HEADING = 'pb-2 text-label uppercase text-muted-foreground';

function initials(name: string) {
  return name.split(' ').map((word) => word[0]).join('').toUpperCase().slice(0, 2);
}

function PlaceRow({ place }: { place: Place }) {
  const t = useTranslations('nav');
  return (
    <li>
      <Link href={place.href} className={ROW}>
        <span>{t(place.messageKey)}</span>
        <ChevronRight aria-hidden="true" className="h-4 w-4 shrink-0 text-muted-foreground" />
      </Link>
    </li>
  );
}

export default function MorePage() {
  const t = useTranslations('nav');
  const { user } = useAuth();
  const signOut = useSignOut();
  const settings = useScrollToHash<HTMLElement>('settings');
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

      <section aria-labelledby="places-heading">
        <h2 id="places-heading" className={HEADING}>{t('places')}</h2>
        <ul className="border-t">
          {morePlaces().map((place) => <PlaceRow key={place.id} place={place} />)}
        </ul>
      </section>

      <section id="settings" ref={settings} aria-labelledby="settings-heading" className="scroll-mt-4 pt-2 lg:scroll-mt-20">
        <h2 id="settings-heading" className={HEADING}>{t('settings')}</h2>
        <ul className="border-t">
          {settingsPlaces().map((place) => <PlaceRow key={place.id} place={place} />)}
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
      </section>
    </div>
  );
}
