import { useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';

import { queryKeys } from '@/lib/hooks/query-keys';
import { useItemPages } from '@/lib/hooks/use-items';

export const ROW_PAGE_SIZE = 20;

export function useRowPieces(group: string) {
  const queryClient = useQueryClient();
  const [pageCount, setPageCount] = useState(1);
  const pages = useItemPages(
    { group, is_archived: false, sort_by: 'wear_count', sort_order: 'desc' },
    pageCount,
    ROW_PAGE_SIZE
  );
  return {
    ...pages,
    fetchNextPage: () => setPageCount(pages.loadedPages + 1),
    refetch: () => queryClient.refetchQueries({ queryKey: queryKeys.items.all }),
  };
}
