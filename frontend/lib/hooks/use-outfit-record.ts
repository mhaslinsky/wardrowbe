import { useQuery } from '@tanstack/react-query';
import { useSession } from 'next-auth/react';
import { ApiError, api } from '@/lib/api';
import { queryKeys } from '@/lib/hooks/query-keys';
import { useSetTokenIfAvailable } from '@/lib/hooks/use-session-token';

type RecordItem = { id: string; type: string; name: string | null; thumbnail_url: string | null };
export type RecordPhoto = { id: string; urls: { image_url?: string; medium_url?: string } };

export type OutfitRecordDetail = {
  id: string;
  notes: string | null;
  rating: number | null;
  ride_along_item_ids: string[];
  pieces: { id: string; type: string; name: string | null; counts: boolean }[];
  wears: {
    id: string;
    local_date: string;
    note: string | null;
    modification_notes: string | null;
    items: RecordItem[];
    photos: RecordPhoto[];
  }[];
  photos: RecordPhoto[];
  suggested_dates: { id: string; suggested_for: string; status: string }[];
  similar: {
    id: string;
    name: string | null;
    rating: number | null;
    added_items: RecordItem[];
    removed_item_ids: string[];
  }[];
};

export function useOutfitRecord(outfitId: string | undefined) {
  const { status } = useSession();
  useSetTokenIfAvailable();

  return useQuery({
    queryKey: queryKeys.outfitRecord(outfitId ?? ''),
    // An old worn copy has no record, which is an answer and not a failure.
    queryFn: () =>
      api.get<OutfitRecordDetail>(`/outfit-records/${outfitId}`).catch((error) => {
        if (error instanceof ApiError && error.status === 404) return null;
        throw error;
      }),
    // Wears and suggestions are also logged from pages that never touch this key.
    refetchOnMount: 'always',
    enabled: !!outfitId && status !== 'loading',
  });
}
