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

const SHOWN_ROLES = [['outer_layer', 'mid_layer', 'base_top', 'full_body', 'suit'], ['bottom'], ['footwear']];

/** Up to three pieces to stand in for a picture: a top, a bottom and shoes where there are any. */
export function picturePieces(outfit: Outfit) {
  const drawn = outfit.items.filter((item) => garmentImageUrl(item, 'small'));
  const picked = SHOWN_ROLES.flatMap((roles) => {
    const found = roles.map((role) => drawn.find((item) => roleOf(item) === role)).find(Boolean);
    return found ? [found] : [];
  });
  return picked.length ? picked : drawn.slice(0, 3);
}

const UNCOUNTED_ROLES = new Set(['socks', 'underwear', 'accessory']);

/** The clothes and shoes worn twice or more over these wears, most worn first. */
export function mostWorn(wears: WearEntry[], limit = 4) {
  const counts = new Map<string, { item: OutfitItem; count: number }>();
  for (const wear of wears) {
    for (const item of wear.outfit.items) {
      if (UNCOUNTED_ROLES.has(roleOf(item))) continue;
      const entry = counts.get(item.id) ?? { item, count: 0 };
      entry.count += 1;
      counts.set(item.id, entry);
    }
  }
  return Array.from(counts.values())
    .filter(({ count }) => count > 1)
    .sort((left, right) => right.count - left.count)
    .slice(0, limit)
    .map(({ item }) => item);
}
