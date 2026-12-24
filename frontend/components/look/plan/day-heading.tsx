import Link from 'next/link';
import { ArrowLeft, ChevronLeft, ChevronRight } from 'lucide-react';
import { useTranslations } from 'next-intl';
import { ScreenTitle } from '@/components/look/screen-title';
import { cn } from '@/lib/utils';

export const DAY_BUTTON = 'flex h-11 w-11 items-center justify-center disabled:opacity-30';

export function DayHeading({ title, first, last, onStep, children }: {
  title: string;
  /** There is no day before this one, or after it. */
  first: boolean;
  last: boolean;
  onStep: (days: 1 | -1) => void;
  children?: React.ReactNode;
}) {
  const t = useTranslations('outfits.day');
  return (
    <>
      <Link href="/dashboard" className="flex min-h-11 w-fit items-center gap-2 font-title text-action uppercase">
        <ArrowLeft className="h-4 w-4" aria-hidden="true" />
        {t('today')}
      </Link>
      <ScreenTitle
        titles={[{ label: title }]}
        action={
          <>
            {children}
            <button type="button" className={DAY_BUTTON} aria-label={t('previous')} disabled={first} onClick={() => onStep(-1)}>
              <ChevronLeft aria-hidden="true" className="h-5 w-5" />
            </button>
            <button type="button" className={DAY_BUTTON} aria-label={t('next')} disabled={last} onClick={() => onStep(1)}>
              <ChevronRight aria-hidden="true" className="h-5 w-5" />
            </button>
          </>
        }
      />
    </>
  );
}

/** At the thumb on a phone, where the button that was pressed may be far down the page. */
export function DayNotice({ children }: { children: string }) {
  return (
    <p
      role="status"
      className={cn(children && 'fixed inset-x-0 bottom-[var(--dock)] z-30 flex min-h-11 items-center border-t bg-background px-4 py-2 lg:static lg:border-0 lg:px-0')}
    >
      {children}
    </p>
  );
}
