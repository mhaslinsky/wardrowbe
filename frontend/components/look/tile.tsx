import Link from 'next/link';
import { PieceCaption } from '@/components/look/piece-caption';
import { Checkbox } from '@/components/ui/checkbox';
import { cn } from '@/lib/utils';

/** For a picture of a piece on the plate. Only see-through ones (stored as PNG with WebP previews) are lifted. */
export function clothesClass(src: string | null | undefined) {
  const seeThrough = /\.(png|webp)$/i.test(src?.split(/[?#]/)[0] ?? '');
  return seeThrough ? 'clothes-picture clothes-lifted' : 'clothes-picture';
}
export const CUT_OUT = 'object-contain px-3.5 py-3 mix-blend-multiply lg:p-3';

export function PiecePlate({ picture, fallback, paper, className, onClick, children }: {
  picture: React.ReactNode;
  fallback?: React.ReactNode;
  /** A shop photo keeps its own white behind it. */
  paper?: boolean;
  className?: string;
  onClick?: () => void;
  children?: React.ReactNode;
}) {
  return (
    <div className={cn('relative aspect-[103/113]', paper ? 'bg-photo-paper' : 'bg-plate', onClick && 'cursor-pointer', className)} onClick={onClick}>
      {picture || (fallback && <div className={cn('flex h-full items-center justify-center text-text', paper ? 'text-photo-ink' : 'text-plate-foreground')}>{fallback}</div>)}
      {children}
    </div>
  );
}

export function Tile({ photo, across = 2, check, selected, brand, extra, name, href, onOpen, heading, action, className, captionClassName, linkClassName, children }: {
  photo: React.ReactNode;
  across?: 2 | 3;
  check?: (checked: boolean) => void;
  selected?: boolean;
  brand?: string | null;
  extra?: React.ReactNode;
  name: string;
  href?: string;
  onOpen?: () => void;
  heading?: boolean;
  action?: React.ReactNode;
  className?: string;
  captionClassName?: string;
  linkClassName?: string;
  children?: React.ReactNode;
}) {
  const words = <span className="line-clamp-2">{name}</span>;
  // The link is taller than the text, which would show part of a third line if it did the clamping.
  const title = href ? (
    <Link href={href} className={cn('block min-h-11', linkClassName)}>{words}</Link>
  ) : onOpen ? (
    <button type="button" onClick={onOpen} className="line-clamp-2 w-full text-left font-sans">{name}</button>
  ) : words;

  return (
    <li className={cn('relative flex min-w-0 flex-col pb-4', selected && 'bg-highlight-soft')}>
      {photo}
      {check && (
        <label className="absolute left-0 top-0 flex h-11 w-11 items-center justify-center">
          <Checkbox checked={selected} aria-label={name} onCheckedChange={(checked) => check(checked === true)} className="bg-background" />
        </label>
      )}
      <div className={cn('flex flex-col pt-2 lg:pt-3', across === 3 ? 'px-2' : 'px-4', className)}>
        <div className={cn('flex items-start gap-1', action && '-mr-4 lg:mr-0')}>
          <PieceCaption className={cn('flex-1', captionClassName)} brand={brand} extra={extra} name={heading ? <span role="heading" aria-level={2}>{title}</span> : title} />
          {action}
        </div>
        {children}
      </div>
    </li>
  );
}
