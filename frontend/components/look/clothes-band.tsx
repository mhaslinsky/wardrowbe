import { cn } from '@/lib/utils';

/** One light band behind a row of pieces, so that dark clothes stay visible on a dark page. */
export function ClothesBand({ className, ...props }: React.HTMLAttributes<HTMLDivElement>) {
  return <div className={cn('flex w-full bg-plate [&>*]:min-w-0 [&>*]:flex-1', className)} {...props} />;
}
