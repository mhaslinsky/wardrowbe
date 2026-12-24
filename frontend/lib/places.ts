import { FAMILY_ENABLED, PAIRINGS_ENABLED } from '@/lib/feature-switches';

export interface Place {
  id: string;
  href: string;
  /** Key in the `nav` messages. */
  messageKey: string;
  /** `main` is in the phone bar and the top bar, `top` only in the top bar. The rest is under More, in two parts. */
  group: 'main' | 'top' | 'more' | 'settings';
  /** Addresses, and everything under them, that mark this place as the current one. */
  claims?: string[];
  feature?: 'pairings' | 'family';
}

const PLACES: Place[] = [
  { id: 'today', href: '/dashboard', messageKey: 'today', group: 'main', claims: ['/dashboard/suggest', '/dashboard/plan'] },
  { id: 'closet', href: '/dashboard/wardrobe', messageKey: 'closet', group: 'main', claims: ['/dashboard/wardrobe', '/dashboard/considering'] },
  { id: 'wishlist', href: '/dashboard/considering', messageKey: 'considering', group: 'top', claims: ['/dashboard/considering'] },
  { id: 'build', href: '/dashboard/outfits/new', messageKey: 'build', group: 'main', claims: ['/dashboard/outfits'] },
  { id: 'history', href: '/dashboard/history', messageKey: 'history', group: 'main', claims: ['/dashboard/history'] },
  { id: 'inspiration', href: '/dashboard/inspiration', messageKey: 'inspiration', group: 'top', claims: ['/dashboard/inspiration'] },
  { id: 'more', href: '/dashboard/more', messageKey: 'more', group: 'main' },
  { id: 'suggest', href: '/dashboard/suggest', messageKey: 'suggestOutfit', group: 'more' },
  { id: 'outfits', href: '/dashboard/outfits', messageKey: 'outfits', group: 'more' },
  { id: 'pairings', href: '/dashboard/pairings', messageKey: 'pairings', group: 'more', feature: 'pairings' },
  { id: 'trips', href: '/dashboard/trips', messageKey: 'trips', group: 'more' },
  { id: 'family', href: '/dashboard/family', messageKey: 'family', group: 'more', feature: 'family' },
  { id: 'familyFeed', href: '/dashboard/family/feed', messageKey: 'familyFeed', group: 'more', feature: 'family' },
  { id: 'aiLearning', href: '/dashboard/learning', messageKey: 'aiLearning', group: 'more' },
  { id: 'analytics', href: '/dashboard/analytics', messageKey: 'analytics', group: 'more' },
  { id: 'selfie', href: '/dashboard/selfie', messageKey: 'selfie', group: 'more' },
  { id: 'look', href: '/dashboard/settings/look', messageKey: 'look', group: 'settings' },
  { id: 'colors', href: '/dashboard/settings/colors', messageKey: 'colors', group: 'settings' },
  { id: 'fit', href: '/dashboard/fit-profile', messageKey: 'fit', group: 'settings' },
  { id: 'washing', href: '/dashboard/settings/washing', messageKey: 'washing', group: 'settings' },
  { id: 'suggestions', href: '/dashboard/settings/suggestions', messageKey: 'suggestions', group: 'settings' },
  { id: 'previewPhoto', href: '/dashboard/settings/preview', messageKey: 'previewPhoto', group: 'settings' },
  { id: 'account', href: '/dashboard/settings/account', messageKey: 'account', group: 'settings' },
  { id: 'notifications', href: '/dashboard/notifications', messageKey: 'notifications', group: 'settings' },
];

// Read on each call so that the feature switches are never captured at import.
export function places(): Place[] {
  const on = { pairings: PAIRINGS_ENABLED, family: FAMILY_ENABLED };
  return PLACES.filter((place) => !place.feature || on[place.feature]);
}

export const phonePlaces = () => places().filter((place) => place.group === 'main');
export const topPlaces = () => places().filter((place) => place.group === 'main' || place.group === 'top');
export const morePlaces = () => places().filter((place) => place.group === 'top' || place.group === 'more');
export const settingsPlaces = () => places().filter((place) => place.group === 'settings');

export const MORE = '/dashboard/more';
export const SETTINGS_ON_MORE = `${MORE}#settings`;
export const PREVIEW_PHOTO_ADDRESS = '/dashboard/settings/preview#preview-photo';
export const LOCATION_ADDRESS = '/dashboard/settings/account#location';

/** Where a link to the old single settings page leads now. */
export function oldSettingsAddress(hash: string): string {
  if (hash === '#fit-profile') return '/dashboard/fit-profile#fit-profile';
  return hash === '#preview-photo' ? PREVIEW_PHOTO_ADDRESS : SETTINGS_ON_MORE;
}

/** The id of the place a bar marks for an address. What no place claims belongs to More. */
export function currentPlace(pathname: string, bar: 'phone' | 'top'): string {
  if (pathname === '/dashboard') return 'today';
  // One outfit's page is reached from History and leads back there; the list and the builder stay with Build.
  if (/^\/dashboard\/outfits\/(?!new$)[^/]+$/.test(pathname)) return 'history';
  const shown = bar === 'phone' ? phonePlaces() : topPlaces();
  // Wishlist has its own place on top; on the phone its address belongs to Closet.
  const narrowFirst = [...shown].sort((first, second) => Number(second.group === 'top') - Number(first.group === 'top'));
  const found = narrowFirst.find((place) =>
    place.claims?.some((claim) => pathname === claim || pathname.startsWith(`${claim}/`)),
  );
  return found?.id ?? 'more';
}
