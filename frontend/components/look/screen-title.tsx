import Link from 'next/link';
import { cn } from '@/lib/utils';

export interface Title {
  label: string;
  count?: number;
  /** Set on a title that leads to the other screen; without it the title names this one. */
  href?: string;
}

function Words({ label, count }: Title) {
  return (
    <>
      {label}
      {count !== undefined && <sup className="ml-1 text-label">{count}</sup>}
    </>
  );
}

export function ScreenTitle({ titles, action, className }: {
  titles: [Title] | [Title, Title];
  action?: React.ReactNode;
  className?: string;
}) {
  return (
    <div className={cn('flex min-h-11 flex-wrap items-center gap-x-6', className)}>
      {titles.map((title) =>
        title.href ? (
          <Link key={title.label} href={title.href} className="flex min-h-11 items-center font-title text-title uppercase text-muted-foreground">
            <span><Words {...title} /></span>
          </Link>
        ) : (
          <h1 key={title.label} aria-current="page" className="text-title uppercase">
            <Words {...title} />
          </h1>
        ),
      )}
      {action && <div className="ml-auto flex items-center font-title text-action uppercase">{action}</div>}
    </div>
  );
}
