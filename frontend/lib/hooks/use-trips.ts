'use client';

import { useMutation, useQueries, useQuery, useQueryClient } from '@tanstack/react-query';
import { useSession } from 'next-auth/react';
import { queryKeys } from '@/lib/hooks/query-keys';
import { api, ApiError } from '@/lib/api';
import { invalidateOutfitCaches } from '@/lib/hooks/cache-invalidation';
import type { Outfit } from '@/lib/hooks/use-outfits';
import { applySessionToken, useSetTokenIfAvailable } from '@/lib/hooks/use-session-token';
import type { Item } from '@/lib/types';

export interface TripRequest {
  destination: string;
  start_date: string;
  end_date: string;
  occasions: string[];
}
export interface Trip extends TripRequest {
  id: string;
  days: { date: string; outfit_id?: string; weather_source: 'forecast' | 'climate'; low: number; high: number }[];
  packing: { item_id: string; name: string | null; count: number; days_worn: number }[];
}

export function useTrips() {
  const { data: session, status } = useSession();
  const client = useQueryClient();
  useSetTokenIfAvailable();
  const trips = useQuery({
    queryKey: queryKeys.trips.list(session?.user?.email),
    queryFn: () => api.get<Trip[]>('/trips'),
    enabled: status !== 'loading',
    meta: { toastsOwnErrors: true },
  });
  const refresh = () => {
    client.invalidateQueries({ queryKey: queryKeys.trips.all });
    invalidateOutfitCaches(client);
  };
  const plan = useMutation({
    meta: { toastsOwnErrors: true },
    mutationFn: (request: TripRequest) => {
      applySessionToken(session);
      return api.post<Trip>('/trips', request);
    },
    onSuccess: refresh,
  });
  const remove = useMutation({
    meta: { toastsOwnErrors: true },
    mutationFn: (id: string) => {
      applySessionToken(session);
      return api.delete<void>(`/trips/${id}`);
    },
    onSuccess: refresh,
  });
  return { trips, plan, remove };
}

/** Reads each ID on its own. One that cannot be read is left out, as is one deleted since it was. */
function useEachById<T>(
  ids: string[],
  queryKey: (id: string) => readonly unknown[],
  path: string,
  enabled: boolean,
) {
  const { status } = useSession();
  const results = useQueries({
    queries: ids.map((id) => ({
      queryKey: queryKey(id),
      queryFn: () => api.get<T>(`${path}/${id}`),
      enabled: enabled && status !== 'loading',
      meta: { toastsOwnErrors: true },
    })),
  });
  return {
    found: new Map(results.flatMap(({ data, error }, index) => (
      data && !(error instanceof ApiError && error.status === 404) ? [[ids[index], data] as const] : []
    ))),
    settled: results.every((result) => !result.isPending),
  };
}

/** The outfits of a trip's days, for their pictures. */
export function useTripOutfits(trip: Trip, enabled: boolean) {
  const ids = Array.from(new Set(trip.days.flatMap((day) => day.outfit_id ?? [])));
  return useEachById<Outfit>(ids, queryKeys.outfit, '/outfits', enabled);
}

/** Packed pieces read on their own, for the ones no day outfit holds. */
export function useTripPieces(ids: string[], enabled: boolean) {
  return useEachById<Item>(ids, queryKeys.item, '/items', enabled).found;
}
