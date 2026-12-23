import Image from 'next/image';
import { garmentImageUrl } from '@/lib/garment-image';
import type { Outfit } from '@/lib/hooks/use-outfits';
import { cn } from '@/lib/utils';
import { outfitPhoto, picturePieces } from './month-data';

const ROWS = ['grid-rows-1', 'grid-rows-1', 'grid-rows-[46fr_54fr]', 'grid-rows-[46fr_54fr_24fr]'];

/** Decorative: the control around it names the day or the outfit. */
export function DayPicture({ outfit, piecesOnly, className }: { outfit: Outfit; piecesOnly?: boolean; className?: string }) {
  const photo = piecesOnly ? null : outfitPhoto(outfit);
  if (photo) {
    return (
      <span className={cn('relative block overflow-hidden', className)}>
        <Image unoptimized src={photo} alt="" fill className="object-cover object-top md:object-contain" />
      </span>
    );
  }
  const pieces = picturePieces(outfit);
  return (
    // Past three, one column would leave each piece too short to make out.
    <span className={cn('grid gap-px overflow-hidden bg-plate p-1', ROWS[pieces.length] ?? 'auto-rows-fr grid-cols-2', className)}>
      {pieces.map((item) => (
        <span key={item.id} className="relative block min-h-0">
          <Image unoptimized src={garmentImageUrl(item, 'small')!} alt="" fill className="object-contain" />
        </span>
      ))}
    </span>
  );
}
