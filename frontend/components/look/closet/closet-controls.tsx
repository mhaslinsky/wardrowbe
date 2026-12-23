'use client';

import { useTranslations } from 'next-intl';
import { ListControls } from '@/components/look/list-controls';
import { FilterControls } from './filter-controls';
import { ClosetView } from './use-closet-view';

const ASKED = { event: 'closet-search', path: '/dashboard/wardrobe' };

export function ClosetControls({ view, ...rest }: {
  view: ClosetView;
  wide: boolean;
  total: number | null | undefined;
  hidden: boolean;
  onSearch: () => void;
}) {
  const t = useTranslations('wardrobe');
  const count = rest.total ?? 0;
  return (
    <ListControls
      {...rest}
      view={{ ...view, clearable: view.narrowed || view.archived }}
      searchId="closet-search"
      asked={ASKED}
      words={{
        search: t('search'),
        closeSearch: t('closet.closeSearch'),
        filterCount: t('closet.filterCount', { count: view.filterCount }),
        matches: t('closet.matches', { count }),
        show: t('closet.show', { count }),
      }}
    >
      <FilterControls view={view} />
    </ListControls>
  );
}
