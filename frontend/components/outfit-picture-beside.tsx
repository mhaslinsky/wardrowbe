import Image from 'next/image';
import type { ReactNode } from 'react';
import { cn } from '@/lib/utils';

// The picture is absolutely filled so the items set the row height; min height keeps it usable for one or two pieces.
export function OutfitPictureBeside({ src, alt, children, pictureClassName }: { src?: string | null; alt: string; children: ReactNode; pictureClassName?: string }) {
  if (!src) return <>{children}</>;
  return (
    <div data-layout="picture-beside" className="grid min-w-0 grid-cols-2 gap-3 md:gap-4">
      <div className="min-w-0">{children}</div>
      <div className={cn('relative min-h-48 overflow-hidden rounded-lg bg-muted', pictureClassName)}>
        <Image unoptimized src={src} alt={alt} fill className="object-contain" sizes="(max-width: 768px) 50vw, 400px" />
      </div>
    </div>
  );
}
