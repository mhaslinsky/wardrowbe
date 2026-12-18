'use client';

import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { useSession } from 'next-auth/react';
import { API_BASE_PATH, api, getAccessToken } from '@/lib/api';
import { DEFAULT_PAGE_SIZE } from '@/lib/pagination';
import { useSetTokenIfAvailable, applySessionToken } from '@/lib/hooks/use-session-token';
import { useUserProfile } from '@/lib/hooks/use-user';
import {
  Family,
  FamilyCreateResponse,
  FamilyMember,
  FamilyRating,
  JoinFamilyResponse,
} from '@/lib/types';
import { queryKeys } from '@/lib/hooks/query-keys';

export function useFamily() {
  const { status } = useSession();
  useSetTokenIfAvailable();

  return useQuery({
    queryKey: queryKeys.family,
    queryFn: () => api.get<Family>('/families/me'),
    enabled: status !== 'loading',
    retry: false, // Don't retry on 404 (user not in family)
  });
}

// Matched by user id because a member's email can change under them, for example when a
// verified sign-in reclaims it and parks this account on a placeholder address.
export function useCurrentFamilyMember(family: Family | undefined): {
  member: FamilyMember | undefined;
  isPending: boolean;
  isError: boolean;
} {
  const { data: profile, isPending, isError } = useUserProfile();
  return { member: family?.members.find((m) => m.id === profile?.id), isPending, isError };
}

export function useCreateFamily() {
  const queryClient = useQueryClient();
  const { data: session } = useSession();

  return useMutation({
    mutationFn: async (name: string) => {
      applySessionToken(session);
      return api.post<FamilyCreateResponse>('/families', { name });
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.family });
    },
  });
}

export function useUpdateFamily() {
  const queryClient = useQueryClient();
  const { data: session } = useSession();

  return useMutation({
    mutationFn: async (name: string) => {
      applySessionToken(session);
      return api.patch<Family>('/families/me', { name });
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.family });
    },
  });
}

export function useJoinFamily() {
  const queryClient = useQueryClient();
  const { data: session } = useSession();

  return useMutation({
    mutationFn: async (inviteCode: string) => {
      applySessionToken(session);
      return api.post<JoinFamilyResponse>('/families/join', { invite_code: inviteCode });
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.family });
    },
  });
}

export function useJoinFamilyByToken() {
  const queryClient = useQueryClient();
  const { data: session } = useSession();

  return useMutation({
    mutationFn: async (token: string) => {
      applySessionToken(session);
      return api.post<JoinFamilyResponse>('/families/join-by-token', { token });
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.family });
    },
  });
}

export function useLeaveFamily() {
  const queryClient = useQueryClient();
  const { data: session } = useSession();

  return useMutation({
    mutationFn: async () => {
      applySessionToken(session);
      return api.post<{ message: string }>('/families/me/leave');
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.family });
    },
  });
}

export function useRegenerateInviteCode() {
  const queryClient = useQueryClient();
  const { data: session } = useSession();

  return useMutation({
    mutationFn: async () => {
      applySessionToken(session);
      return api.post<{ invite_code: string }>('/families/me/regenerate-code');
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.family });
    },
  });
}

export function useInviteMember() {
  const queryClient = useQueryClient();
  const { data: session } = useSession();

  return useMutation({
    mutationFn: async ({ email, role }: { email: string; role?: string }) => {
      applySessionToken(session);
      return api.post<{ id: string; email: string; expires_at: string; email_sent: boolean }>(
        '/families/me/invite',
        { email, role: role || 'member' }
      );
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.family });
    },
  });
}

export function useCancelInvite() {
  const queryClient = useQueryClient();
  const { data: session } = useSession();

  return useMutation({
    mutationFn: async (inviteId: string) => {
      applySessionToken(session);
      return api.delete(`/families/me/invites/${inviteId}`);
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.family });
    },
  });
}

export function useUpdateMemberRole() {
  const queryClient = useQueryClient();
  const { data: session } = useSession();

  return useMutation({
    mutationFn: async ({ memberId, role }: { memberId: string; role: string }) => {
      applySessionToken(session);
      return api.patch<FamilyMember>(`/families/me/members/${memberId}`, { role });
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.family });
    },
  });
}

export function useRemoveMember() {
  const queryClient = useQueryClient();
  const { data: session } = useSession();

  return useMutation({
    mutationFn: async (memberId: string) => {
      applySessionToken(session);
      return api.delete(`/families/me/members/${memberId}`);
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.family });
    },
  });
}

export type FamilyOutfitRating = FamilyRating & { updated_at: string };

export type FamilyFeedEntry = {
  wear_id: string;
  outfit_id: string;
  local_date: string;
  name: string | null;
  occasion: string | null;
  items: { id: string; type: string; name: string | null; thumbnail_url: string | null }[];
  family_ratings: FamilyOutfitRating[];
  family_rating_average: number | null;
};

export type FamilyFeedPage = {
  entries: FamilyFeedEntry[];
  total: number;
  page: number;
  page_size: number;
  has_more: boolean;
};

export function useFamilyWears(
  memberId: string | undefined,
  page = 1,
  pageSize = DEFAULT_PAGE_SIZE
) {
  const { status } = useSession();
  useSetTokenIfAvailable();

  return useQuery({
    queryKey: queryKeys.familyOutfits.wears(memberId, page, pageSize),
    queryFn: () =>
      api.get<FamilyFeedPage>(`/families/members/${memberId}/wears`, {
        params: { page: String(page), page_size: String(pageSize) },
      }),
    enabled: !!memberId && status !== 'loading',
  });
}

// Each person keeps one rating per outfit, so the new one replaces theirs on every wear of it.
function withRating(
  entry: FamilyFeedEntry,
  outfitId: string,
  rating: FamilyOutfitRating
): FamilyFeedEntry {
  if (entry.outfit_id !== outfitId) return entry;
  const ratings = [
    rating,
    ...entry.family_ratings.filter((other) => other.user_id !== rating.user_id),
  ];
  const total = ratings.reduce((sum, other) => sum + other.rating, 0);
  return { ...entry, family_ratings: ratings, family_rating_average: total / ratings.length };
}

export function useRateFamilyOutfit() {
  const queryClient = useQueryClient();
  const { data: session } = useSession();

  return useMutation({
    mutationFn: async ({
      outfitId,
      rating,
      comment,
    }: {
      outfitId: string;
      rating: number;
      comment?: string;
    }) => {
      applySessionToken(session);
      const token = getAccessToken();
      const response = await fetch(`${API_BASE_PATH}/families/outfits/${outfitId}/rating`, {
        method: 'PUT',
        body: JSON.stringify({ rating, comment: comment ?? null }),
        credentials: 'include',
        headers: {
          'Content-Type': 'application/json',
          ...(token ? { Authorization: `Bearer ${token}` } : {}),
        },
      });
      if (!response.ok) throw new Error('Family rating request failed');
      return (await response.json()) as FamilyOutfitRating;
    },
    onSuccess: async (saved, { outfitId }) => {
      queryClient.setQueriesData<FamilyFeedPage>(
        { queryKey: queryKeys.familyOutfits.wearsAll },
        (page) =>
          page && {
            ...page,
            entries: page.entries.map((entry) => withRating(entry, outfitId, saved)),
          }
      );
      await queryClient.invalidateQueries({ queryKey: queryKeys.familyOutfits.wearsAll });
    },
  });
}

export function useRemoveFamilyRating() {
  const queryClient = useQueryClient();

  return useMutation({
    meta: { toastsOwnErrors: true },
    mutationFn: (outfitId: string) => api.delete<void>(`/families/outfits/${outfitId}/rating`),
    onSuccess: async (_, outfitId) => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: queryKeys.familyOutfits.all }),
        queryClient.invalidateQueries({ queryKey: queryKeys.outfits.all }),
        queryClient.invalidateQueries({ queryKey: queryKeys.outfit(outfitId) }),
      ]);
    },
  });
}
