import { ApiError } from '@/lib/api';

function isConflict(error: unknown, code: string): boolean {
  if (!(error instanceof ApiError)) return false;
  if (error.status !== 409) return false;
  const data = error.data as { detail?: { error_code?: string } } | undefined;
  return data?.detail?.error_code === code;
}

export const isWornImmutableError = (error: unknown) => isConflict(error, 'OUTFIT_WORN_IMMUTABLE');

/** A new outfit with the main pieces of the one it started from. */
export const isSameOutfitError = (error: unknown) => isConflict(error, 'SAME_OUTFIT');

/** A delete that did not ask to undo the outfit's wears. */
export const isHasWearsError = (error: unknown) => isConflict(error, 'OUTFIT_HAS_WEARS');
