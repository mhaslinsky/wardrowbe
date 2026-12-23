import { useInfiniteQuery } from '@tanstack/react-query';
import { useSession } from 'next-auth/react';

import { api } from '@/lib/api';
import { queryKeys } from '@/lib/hooks/query-keys';
import { useSetTokenIfAvailable } from '@/lib/hooks/use-session-token';
import type { Item, ItemListResponse } from '@/lib/types';

export const ROW_PAGE_SIZE = 20;

export function useRowPieces(group: string) {
  const { status } = useSession();
  useSetTokenIfAvailable();
  return useInfiniteQuery({
    queryKey: queryKeys.buildRow(group),
    queryFn: ({ pageParam }) =>
      api.get<ItemListResponse>('/items', {
        params: {
          group,
          is_archived: 'false',
          sort_by: 'wear_count',
          sort_order: 'desc',
          page: String(pageParam),
          page_size: String(ROW_PAGE_SIZE),
        },
      }),
    initialPageParam: 1,
    getNextPageParam: (last) => (last.has_more ? last.page + 1 : undefined),
    select: (data) => data.pages.flatMap((page) => page.items as Item[]),
    enabled: status !== 'loading',
  });
}
