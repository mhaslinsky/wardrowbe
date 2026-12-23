'use client';

import { MoreHorizontal } from 'lucide-react';
import { useTranslations } from 'next-intl';
import { ScreenTitle } from '@/components/look/screen-title';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import { useConsidering } from '@/lib/hooks/use-considering';
import { useItems } from '@/lib/hooks/use-items';
import { cn } from '@/lib/utils';
import { ClosetView, GROUPS } from './use-closet-view';

export function ClosetHeader({ view, onAdd, onSelect, onExport }: {
  view: ClosetView;
  onAdd: () => void;
  onSelect: () => void;
  onExport: () => void;
}) {
  const t = useTranslations('wardrobe');
  // The whole closet, whatever the list below is narrowed to.
  const closet = useItems({ is_archived: false }, 1, 1);
  const { shelf } = useConsidering('considering');
  const viewLabel = t('closet.view', { count: view.across });

  return (
    <div>
      <ScreenTitle
        className="gap-x-4"
        titles={[
          { label: t('closet.title'), count: closet.data?.total },
          { label: t('considering.title'), count: shelf.data?.length, href: '/dashboard/considering' },
        ]}
        action={
          <>
            <button
              type="button"
              className="min-h-11 min-w-11 uppercase max-[389px]:hidden lg:hidden"
              onClick={view.toggleAcross}
            >
              {viewLabel}
            </button>
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <button type="button" aria-label={t('closet.menu')} className="-mr-3 flex h-11 w-11 items-center justify-center">
                  <MoreHorizontal aria-hidden className="h-5 w-5" />
                </button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end">
                <DropdownMenuItem className="min-h-11" onSelect={onAdd}>{t('actions.addItem')}</DropdownMenuItem>
                <DropdownMenuItem className="min-h-11" onSelect={onSelect}>{t('closet.select')}</DropdownMenuItem>
                {!view.archived && (
                  <DropdownMenuItem className="min-h-11" onSelect={onExport}>{t('actions.export')}</DropdownMenuItem>
                )}
                <DropdownMenuItem className="min-h-11 min-[390px]:hidden" onSelect={view.toggleAcross}>
                  {viewLabel}
                </DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
          </>
        }
      />
      <div role="group" aria-label={t('closet.groups')} className="-mx-2 flex overflow-x-auto [scrollbar-width:none]">
        {(['all', ...GROUPS] as const).map((group) => (
          <button
            key={group}
            type="button"
            aria-pressed={view.group === group}
            onClick={() => view.chooseGroup(group)}
            className={cn(
              'flex min-h-11 min-w-11 shrink-0 items-center justify-center px-2 text-label uppercase',
              view.group === group ? 'font-bold text-highlight' : 'text-muted-foreground',
            )}
          >
            <span className={cn('border-b-2 pb-[3px] pt-1', view.group === group ? 'border-current' : 'border-transparent')}>
              {t(`closet.group.${group}`)}
            </span>
          </button>
        ))}
      </div>
    </div>
  );
}
