'use client';

import { useEffect, useRef } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useSession } from 'next-auth/react';
import { api, ApiError, NetworkError, API_BASE_PATH, getAccessToken } from '@/lib/api';
import { useSetTokenIfAvailable } from '@/lib/hooks/use-session-token';
import type { PreviewPose } from '@/lib/generated/preview-poses';
import { queryKeys } from '@/lib/hooks/query-keys';
import { invalidateOutfitCaches } from '@/lib/hooks/cache-invalidation';

export type PreviewAngle = 'front' | 'quarter' | 'side';
export const previewAngles: PreviewAngle[] = ['front', 'quarter', 'side'];
type PreviewPhotos = Partial<Record<PreviewAngle, PreviewPhoto>>;
export interface PreviewPhoto { image_url: string; medium_url: string }
export interface OutfitPreview extends PreviewPhoto { created_at: string; stale: boolean; stale_reasons?: ('clothes' | 'person' | 'preferences' | 'unknown')[]; comment: string }

export function previewErrorCode(error: unknown): string | undefined {
  if (!error || !(error instanceof ApiError) || !error.data || typeof error.data !== 'object') return;
  const detail = (error.data as { detail?: unknown }).detail;
  if (typeof detail === 'string') return detail;
  if (!detail || typeof detail !== 'object') return;
  const { code, error_code } = detail as { code?: unknown; error_code?: unknown };
  return typeof code === 'string' ? code : typeof error_code === 'string' ? error_code : undefined;
}

function checkedPhoto<Value extends PreviewPhoto>(value: Value): Value {
  if (!value || typeof value.image_url !== 'string' || !value.image_url) throw new Error('Invalid photo');
  return value;
}

function checkedPhotos(value: { photos?: PreviewPhotos } & Partial<PreviewPhoto>): PreviewPhotos {
  if (value?.photos && typeof value.photos === 'object' && !Array.isArray(value.photos)) {
    const entries = Object.entries(value.photos);
    if (!entries.length) throw new Error('Invalid photos');
    for (const [angle, photo] of entries) {
      if (!previewAngles.includes(angle as PreviewAngle)) throw new Error('Invalid angle');
      checkedPhoto(photo);
    }
    return value.photos;
  }
  return { front: checkedPhoto(value as PreviewPhoto) };
}

export function usePreviewPhoto() {
  const { status, data: session } = useSession();
  useSetTokenIfAvailable();
  const client = useQueryClient();
  const query = useQuery({
    queryKey: queryKeys.previewPhoto, retry: false, gcTime: 0, meta: { toastsOwnErrors: true },
    enabled: status !== 'loading',
    queryFn: async () => {
      try { return checkedPhotos(await api.get<{ photos?: PreviewPhotos } & Partial<PreviewPhoto>>('/users/me/preview-photo')); }
      catch (error) {
        if (error instanceof ApiError && error.status === 404 && previewErrorCode(error) === 'NO_PREVIEW_PHOTO') return null;
        throw error;
      }
    },
  });
  const refresh = async () => {
    await client.cancelQueries({ queryKey: queryKeys.outfitPreviews });
    await client.resetQueries({ queryKey: queryKeys.outfitPreviews });
    await Promise.all([
      client.invalidateQueries({ queryKey: queryKeys.previewPhoto }),
      client.invalidateQueries({ queryKey: queryKeys.outfitPreviews }),
    ]);
  };
  const upload = useMutation({
    meta: { toastsOwnErrors: true },
    mutationFn: async ({ file, angle }: { file: File; angle: PreviewAngle }) => {
      const body = new FormData();
      body.append('image', file);
      const token = session?.accessToken || getAccessToken();
      const response = await fetch(`${API_BASE_PATH}/users/me/preview-photo${angle === 'front' ? '' : `?angle=${angle}`}`, {
        method: 'PUT', body, credentials: 'include',
        headers: token ? { Authorization: `Bearer ${token}` } : {},
      });
      if (!response.ok) throw new ApiError('Photo update failed', response.status, await response.json());
      return checkedPhotos(await response.json());
    },
    onSuccess: refresh,
  });
  const remove = useMutation({
    meta: { toastsOwnErrors: true },
    mutationFn: async (angle: PreviewAngle) => { await api.delete(`/users/me/preview-photo${angle === 'front' ? '' : `?angle=${angle}`}`); },
    onSuccess: refresh,
  });
  return { photo: query.data?.front, photos: query.data, loading: query.isPending, pending: upload.isPending || remove.isPending,
    error: query.isError || upload.isError || remove.isError,
    save: async (file?: File, angle: PreviewAngle = 'front') => {
      upload.reset(); remove.reset();
      try { if (file) await upload.mutateAsync({ file, angle }); else await remove.mutateAsync(angle); return true; }
      catch { return false; }
    } };
}

function pausePoll(signal: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    const abort = () => { clearTimeout(timer); reject(new Error('Preview cancelled')); };
    const timer = setTimeout(() => { signal.removeEventListener('abort', abort); resolve(); }, 2000);
    signal.addEventListener('abort', abort, { once: true });
    if (signal.aborted) abort();
  });
}

function previewDeadline(signal: AbortSignal) {
  const controller = new AbortController();
  const abort = () => controller.abort();
  signal.addEventListener('abort', abort, { once: true });
  if (signal.aborted) abort();
  const timer = setTimeout(abort, 200_000);
  return { signal: controller.signal, clear: () => { clearTimeout(timer); signal.removeEventListener('abort', abort); } };
}

/** `itemIds` are the pieces the caller means to see; the server refuses a record that holds others. */
export function useOutfitPreview(outfitId: string, itemIds?: string[]) {
  useSetTokenIfAvailable();
  const client = useQueryClient();
  const active = useRef<AbortController | null>(null);
  useEffect(() => () => { active.current?.abort(); }, []);
  const pieces = itemIds && [...itemIds].sort();
  const key = pieces ? [...queryKeys.outfitPreview(outfitId), pieces.join()] : queryKeys.outfitPreview(outfitId);
  const asked = pieces ? `?${new URLSearchParams(pieces.map((id) => ['item_ids', id]))}` : '';
  const sent = pieces && { item_ids: pieces };
  const read = async (signal?: AbortSignal) => {
    try { return checkedPhoto(await api.get<OutfitPreview>(`/outfits/${outfitId}/preview${asked}`, { signal })); }
    catch (error) {
      if (error instanceof ApiError && error.status === 404 && ['NO_PREVIEW', 'NO_PREVIEW_PHOTO'].includes(previewErrorCode(error) ?? '')) return null;
      throw error;
    }
  };
  // A saved note can change the preview preferences.
  const refreshPreferences = () => { void client.invalidateQueries({ queryKey: queryKeys.preferences }); };
  const query = useQuery({
    queryKey: key, queryFn: ({ signal }) => read(signal),
    enabled: Boolean(outfitId),
    retry: false, gcTime: 0,
    meta: { toastsOwnErrors: true },
  });
  const mutation = useMutation({
    meta: { toastsOwnErrors: true },
    mutationFn: async ({ regenerate, signal, note, comparisonCallId, pose }: { regenerate: boolean; signal: AbortSignal; note?: string; comparisonCallId?: string; pose?: PreviewPose }) => {
      const previousCreatedAt = client.getQueryData<OutfitPreview>(key)?.created_at;
      if (!regenerate) {
        const saved = await client.fetchQuery({ queryKey: key, queryFn: ({ signal: querySignal }) => read(querySignal), staleTime: 0, retry: false, meta: { toastsOwnErrors: true } });
        if (saved) return saved;
      }
      if (signal.aborted) throw new Error('Preview cancelled');
      const request = previewDeadline(signal);
      try { return checkedPhoto(await api.post<OutfitPreview>(`/outfits/${outfitId}/preview${regenerate ? '?regenerate=true' : ''}`, regenerate ? { ...sent, note: note ?? '', ...(comparisonCallId ? { comparison_call_id: comparisonCallId } : {}), ...(pose ? { pose } : {}) } : sent, { signal: request.signal })); }
      catch (error) {
        if (signal.aborted) throw error;
        const inProgress = error instanceof ApiError && error.status === 409 && previewErrorCode(error) === 'PREVIEW_IN_PROGRESS';
        const interrupted = (error instanceof ApiError && [504, 524].includes(error.status)) || error instanceof NetworkError || request.signal.aborted;
        if (!inProgress && !interrupted) throw error;
        if (inProgress && regenerate && note?.trim()) throw error;
      }
      finally { request.clear(); }
      const polling = previewDeadline(signal);
      try {
        const deadline = Date.now() + 200_000;
        while (Date.now() < deadline) {
          await pausePoll(polling.signal);
          const saved = await read(polling.signal);
          if (saved && (!regenerate || (typeof saved.created_at === 'string' && saved.created_at !== previousCreatedAt))) return saved;
        }
        throw new Error('Preview timed out');
      }
      finally { polling.clear(); }
    },
    onSuccess: (preview, { signal, note }) => { if (note?.trim()) refreshPreferences(); if (!signal.aborted) { client.setQueryData(key, preview); invalidateOutfitCaches(client, outfitId); } },
  });
  const feedback = useMutation({
    meta: { toastsOwnErrors: true },
    mutationFn: ({ note, previewCreatedAt }: { note: string; previewCreatedAt: string }) => api.post<OutfitPreview>(`/outfits/${outfitId}/preview/feedback`, { kind: 'comment', note, preview_created_at: previewCreatedAt }),
    onSuccess: async () => { refreshPreferences(); await client.invalidateQueries({ queryKey: key }); },
  });
  const saveComment = async (note: string, previewCreatedAt: string) => {
    if (active.current || removal.isPending || feedback.isPending) return false;
    feedback.reset();
    try { await feedback.mutateAsync({ note, previewCreatedAt }); return true; }
    catch { return false; }
  };
  const removal = useMutation({
    meta: { toastsOwnErrors: true },
    mutationFn: async () => { await api.delete(`/outfits/${outfitId}/preview`); },
    onSuccess: async () => {
      await client.cancelQueries({ queryKey: key });
      client.setQueryData(key, null);
      invalidateOutfitCaches(client, outfitId);
    },
  });
  const remove = async () => {
    if (active.current) return false;
    mutation.reset(); removal.reset(); comparison.reset();
    try { await removal.mutateAsync(); return true; }
    catch { return false; }
  };
  const comparison = useMutation({
    meta: { toastsOwnErrors: true },
    mutationFn: () => api.post<{ note: string; call_id: string }>(`/outfits/${outfitId}/preview/compare`),
  });
  const compare = async () => {
    if (active.current || comparison.isPending || removal.isPending || feedback.isPending) return null;
    comparison.reset();
    try { return await comparison.mutateAsync(); }
    catch { return null; }
  };
  const draw = async (regenerate = false, note?: string, comparisonCallId?: string, pose?: PreviewPose) => {
    if (active.current || removal.isPending) return false;
    removal.reset(); comparison.reset();
    const controller = new AbortController();
    active.current = controller;
    const cancelRead = () => { void client.cancelQueries({ queryKey: key }); };
    controller.signal.addEventListener('abort', cancelRead, { once: true });
    try { await mutation.mutateAsync({ regenerate, signal: controller.signal, note, comparisonCallId, pose }); return true; }
    catch { return false; }
    finally { controller.signal.removeEventListener('abort', cancelRead); if (active.current === controller) active.current = null; }
  };
  return { preview: query.data, pending: mutation.isPending || removal.isPending || feedback.isPending || comparison.isPending, comparisonPending: comparison.isPending, comparisonError: comparison.isError, error: (query.isError || mutation.isError || removal.isError || (feedback.isError && !(feedback.error instanceof ApiError && feedback.error.status === 409))) && !['NO_PREVIEW_PHOTO', 'PREVIEW_IN_PROGRESS'].includes(previewErrorCode(mutation.error) ?? ''),
    conflict: mutation.isError && previewErrorCode(mutation.error) === 'PREVIEW_IN_PROGRESS',
    commentConflict: feedback.isError && previewErrorCode(feedback.error) === 'PREVIEW_CHANGED',
    missingPhoto: previewErrorCode(mutation.error) === 'NO_PREVIEW_PHOTO',
    piecesChanged: [query.error, mutation.error].some((error) => previewErrorCode(error) === 'PREVIEW_PIECES_CHANGED'), draw, remove, saveComment, compare };
}
