import { ApiError } from '@/lib/api';

/**
 * Only a refusal says a change did not go through. A lost connection, a 5xx or an answer that
 * cannot be read leaves that unknown.
 */
export function wasRefused(error: unknown): boolean {
  return error instanceof ApiError && error.status >= 400 && error.status < 500;
}
