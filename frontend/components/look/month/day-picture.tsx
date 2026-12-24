import Image from 'next/image';
import { clothesClass } from '@/components/look/tile';
import { garmentImageUrl } from '@/lib/garment-image';
import type { Outfit } from '@/lib/hooks/use-outfits';
import { cn } from '@/lib/utils';
import { outfitPhoto, picturePieces } from './month-data';

const ROWS = ['grid-rows-1', 'grid-rows-1', 'grid-rows-[46fr_54fr]', 'grid-rows-[46fr_54fr_24fr]'];

/** Decorative: the control around it names the day or the outfit. */
export function DayPicture({ outfit, piecesOnly, most, fit = 'cover', className }: {
  outfit: Outfit;
  piecesOnly?: boolean;
  /** How many pieces there is room for. */
  most?: number;
  /** `contain` shows the whole photo, on the plate where it does not fill the frame. */
  fit?: 'cover' | 'contain';
  className?: string;
}) {
  const photo = piecesOnly ? null : outfitPhoto(outfit);
  if (photo) {
    return (
      <span className={cn('relative block overflow-hidden', fit === 'contain' && 'bg-plate', className)}>
        <Image unoptimized src={photo} alt="" fill className={fit === 'contain' ? 'object-contain' : 'object-cover object-top md:object-contain'} />
      </span>
    );
  }
  const pieces = picturePieces(outfit, most);
  return (
    // Past three, one column would leave each piece too short to make out.
    <span className={cn('grid gap-px overflow-hidden bg-plate p-1', ROWS[pieces.length] ?? 'auto-rows-fr grid-cols-2', className)}>
      {pieces.map((item) => (
        <span key={item.id} className="relative block min-h-0">
          <Image unoptimized src={garmentImageUrl(item, 'small')!} alt="" fill className={`${clothesClass(garmentImageUrl(item, 'small'))} object-contain`} />
        </span>
      ))}
    </span>
  );
}
