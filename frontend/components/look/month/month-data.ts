import { SMALL_ROLES } from '@/components/look/outfit/pieces';
import { rideAlongRoles } from '@/components/washing-settings';
import { garmentImageUrl } from '@/lib/garment-image';
import { ITEM_ROLE } from '@/lib/generated/garment-vocabulary';
import type { Outfit } from '@/lib/hooks/use-outfits';
import type { WearEntry } from '@/lib/hooks/use-wears';
import type { OutfitItem } from '@/lib/types';

const roleOf = (item: OutfitItem) => ITEM_ROLE[item.type.trim().toLowerCase()] ?? '';

/** The wear's own photo, else the AI picture the outfit was set to show. */
export function outfitPhoto(outfit: Outfit) {
  return outfit.selfie_photo?.medium_url || outfit.selfie_photo?.image_url || outfit.card_image_url || null;
}

/** Whether that picture was drawn by the AI. */
export function isDrawnPicture(outfit: Outfit) {
  return !outfit.selfie_photo && outfit.card_image_choice === 'preview';
}

const ROLE_ORDER = ['outer_layer', 'mid_layer', 'base_top', 'full_body', 'suit', 'bottom', 'footwear'];
const rank = (item: OutfitItem) => (ROLE_ORDER.indexOf(roleOf(item)) + 1) || ROLE_ORDER.length + 1;

/** The main pieces that stand in for a picture, top to toe; an outfit of small ones only shows those. */
export function picturePieces(outfit: Outfit, most = Infinity) {
  const drawn = outfit.items.filter((item) => garmentImageUrl(item, 'small'));
  const main = drawn.filter((item) => !SMALL_ROLES.has(roleOf(item)));
  const pieces = (main.length ? main : drawn).sort((left, right) => rank(left) - rank(right));
  // The last two are the bottom and the shoes, which stay in.
  return pieces.length > most ? [...pieces.slice(0, most - 2), ...pieces.slice(-2)] : pieces;
}

/** The clothes and shoes worn twice or more over these wears, most worn first. */
export function mostWorn(wears: WearEntry[]) {
  const counts = new Map<string, { item: OutfitItem; count: number }>();
  for (const wear of wears) {
    for (const item of wear.outfit.items) {
      if (rideAlongRoles.has(roleOf(item))) continue;
      const entry = counts.get(item.id) ?? { item, count: 0 };
      entry.count += 1;
      counts.set(item.id, entry);
    }
  }
  return Array.from(counts.values())
    .filter(({ count }) => count > 1)
    .sort((left, right) => right.count - left.count)
    .map(({ item }) => item);
}
