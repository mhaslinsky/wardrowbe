// Drafts under this key name no account, so they are shown to nobody.
const UNOWNED_KEY = 'studio_draft_v1';
const draftKey = (owner: string) => `studio_draft_v2:${owner}`;
const DRAFT_TTL_MS = 24 * 60 * 60 * 1000;

export interface StudioDraft {
  items: string[];
  name: string;
  occasion: string | null;
  held?: Partial<Record<'layer' | 'top' | 'bottom' | 'shoes', string>>;
  pins?: ('layer' | 'top' | 'bottom' | 'shoes')[];
  timestamp: number;
}

export function saveDraft(
  owner: string,
  draft: Omit<StudioDraft, 'timestamp'>
): void {
  if (typeof window === 'undefined') return;
  try {
    const payload: StudioDraft = { ...draft, timestamp: Date.now() };
    window.localStorage.setItem(draftKey(owner), JSON.stringify(payload));
  } catch {
    // localStorage full or disabled
  }
}

export function loadDraft(owner: string): StudioDraft | null {
  if (typeof window === 'undefined') return null;
  try {
    window.localStorage.removeItem(UNOWNED_KEY);
    const raw = window.localStorage.getItem(draftKey(owner));
    if (!raw) return null;
    const draft = JSON.parse(raw) as StudioDraft;
    if (!draft || typeof draft.timestamp !== 'number') return null;
    if (Date.now() - draft.timestamp > DRAFT_TTL_MS) {
      window.localStorage.removeItem(draftKey(owner));
      return null;
    }
    return draft;
  } catch {
    return null;
  }
}

export function clearDraft(owner: string): void {
  if (typeof window === 'undefined') return;
  try {
    window.localStorage.removeItem(draftKey(owner));
  } catch {
    // noop
  }
}
