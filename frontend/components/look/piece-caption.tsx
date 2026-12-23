import { cn } from '@/lib/utils';

export function PieceCaption({ brand, name, extra, className }: {
  brand?: string | null;
  name: React.ReactNode;
  extra?: React.ReactNode;
  className?: string;
}) {
  return (
    <div className={cn('min-w-0', className)}>
      {(brand || extra) && (
        <div className="flex items-baseline justify-between gap-2 text-muted-foreground">
          <span className="min-w-0 truncate text-label font-semibold uppercase">{brand}</span>
          {extra && <span className="shrink-0 whitespace-nowrap text-label font-normal tracking-normal">{extra}</span>}
        </div>
      )}
      <p className="break-words text-text font-semibold leading-[19px]">{name}</p>
    </div>
  );
}
