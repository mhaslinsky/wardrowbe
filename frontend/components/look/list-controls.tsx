'use client';

import { useEffect, useRef, useState } from 'react';
import { useRouter, useSearchParams } from 'next/navigation';
import { X } from 'lucide-react';
import { useTranslations } from 'next-intl';
import { ActionBar } from '@/components/look/action-bar';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { useCover } from '@/components/look/use-cover';
import { cn } from '@/lib/utils';

const UNDER_THE_SHEET = 'nav, [data-action-bar]';

export interface ListView {
  search: string;
  setSearch: (next: string) => void;
  filterCount: number;
  clearable: boolean;
  clear: () => void;
}

/**
 * On a phone, Search and Filter at the thumb and what each of them opens; on a computer, the same
 * controls in a column beside the grid.
 */
export function ListControls({ view, words, searchId, asked, wide, total, hidden, onSearch, children }: {
  view: ListView;
  words: { search: string; closeSearch: string; filterCount: string; matches: string; show: string };
  searchId: string;
  /** A search asked for from outside the list: by an event, or by ?find=1 on this page. */
  asked?: { event: string; path: string };
  /** What Filter holds. */
  children: React.ReactNode;
  wide: boolean;
  /** How many the list's own query matches; unknown while it loads. */
  total: number | null | undefined;
  /** While selecting, the toolbar takes this place; a search from the top bar still has to work. */
  hidden: boolean;
  onSearch: () => void;
}) {
  const tc = useTranslations('common');
  const searchParams = useSearchParams();
  const router = useRouter();
  const [open, setOpen] = useState<'search' | 'filter' | null>(() => (view.search ? 'search' : null));
  const input = useRef<HTMLInputElement>(null);
  const focusWanted = useRef(false);
  const panel = useRef<HTMLDivElement>(null);
  // Words that narrow the list stay in sight.
  const shown = open ?? (view.search ? 'search' : null);

  const returnFocus = useRef(false);
  const closeFilter = () => {
    returnFocus.current = true;
    setOpen(null);
  };

  useEffect(() => {
    if (shown === 'filter') panel.current?.focus();
    else if (returnFocus.current) {
      returnFocus.current = false;
      document.querySelector<HTMLElement>('[data-action-bar] > :last-child')?.focus();
    }
  }, [shown]);

  const covering = shown === 'filter' && !hidden && !wide;
  useCover(UNDER_THE_SHEET, covering);
  // Anything reached by keyboard scrolls to above the sheet, not behind it.
  useEffect(() => {
    if (!covering) return;
    const root = document.documentElement;
    root.style.scrollPaddingBottom = '62dvh';
    return () => {
      root.style.scrollPaddingBottom = '';
    };
  }, [covering]);

  const openSearch = () => {
    if (hidden) onSearch();
    focusWanted.current = true;
    setOpen('search');
    input.current?.focus();
  };

  useEffect(() => {
    if (hidden || open !== 'search' || !focusWanted.current) return;
    focusWanted.current = false;
    input.current?.focus();
  }, [open, hidden]);

  const latestOpen = useRef(openSearch);
  latestOpen.current = openSearch;
  useEffect(() => {
    const wanted = () => latestOpen.current();
    if (!asked) return;
    window.addEventListener(asked.event, wanted);
    return () => window.removeEventListener(asked.event, wanted);
  }, [asked?.event]); // eslint-disable-line react-hooks/exhaustive-deps

  // Search in the top bar arrives as ?find=1: put the cursor in the box, once per press.
  useEffect(() => {
    if (!asked || !searchParams.has('find')) return;
    openSearch();
    const params = new URLSearchParams(window.location.search);
    params.delete('find');
    const next = params.toString();
    router.replace(next ? `${asked.path}?${next}` : asked.path, { scroll: false });
  }, [searchParams, router]); // eslint-disable-line react-hooks/exhaustive-deps

  if (hidden) return null;

  const { clearable } = view;
  const searchBox = (
    <div className="flex items-center gap-2">
      <Input
        ref={input}
        id={searchId}
        type="search"
        aria-label={words.search}
        placeholder={words.search}
        value={view.search}
        onChange={(event) => view.setSearch(event.target.value)}
        onFocus={() => setOpen('search')}
        className="h-11"
      />
      {(!wide || view.search) && (
        <button
          type="button"
          aria-label={words.closeSearch}
          className="flex h-11 w-11 shrink-0 items-center justify-center"
          onClick={() => {
            view.setSearch('');
            setOpen(null);
          }}
        >
          <X aria-hidden className="h-5 w-5" />
        </button>
      )}
    </div>
  );

  if (wide) {
    return (
      <aside data-filter-column aria-label={tc('filter')} className="sticky top-20 max-h-[calc(100dvh-6rem)] w-[22rem] shrink-0 self-start overflow-y-auto border-r">
        <div className="px-4">{searchBox}</div>
        {children}
        <div className="flex min-h-14 items-center justify-between gap-2 border-t px-4">
          <p role="status" className="text-label uppercase">
            {total === undefined ? tc('loading') : total !== null && words.matches}
          </p>
          <Button
            variant="ghost"
            className="h-11"
            disabled={!clearable}
            onClick={() => {
              view.clear();
              input.current?.focus();
            }}
          >
            {tc('clear')}
          </Button>
        </div>
      </aside>
    );
  }

  return (
    <>
      <ActionBar
        // The sheet covers the bar, so nothing under it takes the keyboard.
        className={cn(shown === 'filter' && 'invisible')}
        first={{ label: tc('search'), onClick: openSearch }}
        second={{
          label: view.filterCount > 0 ? words.filterCount : tc('filter'),
          onClick: () => setOpen('filter'),
          main: true,
        }}
      />
      {shown && (
        // Room to scroll the end of the list above the panel.
        <div aria-hidden className={cn('order-last shrink-0', shown === 'filter' ? 'h-[62dvh]' : 'h-16')} />
      )}
      {shown === 'search' && (
        <div className="fixed inset-x-0 bottom-[var(--dock)] z-40 border-t bg-background px-4 py-2">
          <div className="mx-auto max-w-3xl">{searchBox}</div>
        </div>
      )}
      {shown === 'filter' && (
        <div
          ref={panel}
          tabIndex={-1}
          role="region"
          aria-label={tc('filter')}
          onKeyDown={(event) => {
            // An open list inside the panel takes its own Escape.
            if (event.key === 'Escape' && !event.defaultPrevented) closeFilter();
          }}
          className="fixed inset-x-0 bottom-0 z-50 flex max-h-[62dvh] flex-col border-t bg-background pb-[env(safe-area-inset-bottom)]"
        >
          <div className="mx-auto min-h-0 w-full max-w-xl flex-1 overflow-y-auto">
            {view.search && (
              <div className="flex items-center justify-between gap-2 pl-4 pr-2">
                <p className="min-w-0 truncate text-text">{`${tc('search')}: ${view.search}`}</p>
                <button
                  type="button"
                  aria-label={words.closeSearch}
                  className="flex h-11 w-11 shrink-0 items-center justify-center"
                  onClick={() => {
                    view.setSearch('');
                    panel.current?.focus();
                  }}
                >
                  <X aria-hidden className="h-5 w-5" />
                </button>
              </div>
            )}
            {children}
          </div>
          <div className="flex h-14 shrink-0 border-t">
            <button
              type="button"
              disabled={!clearable}
              onClick={() => {
                view.clear();
                // Clear turns disabled and would drop the focus out of the sheet.
                panel.current?.focus();
              }}
              className="flex-1 font-title text-action uppercase disabled:text-muted-foreground"
            >
              {tc('clear')}
            </button>
            <button type="button" onClick={closeFilter} className="flex-1 bg-primary font-title text-action uppercase text-primary-foreground">
              {total === undefined ? tc('loading') : total === null ? tc('close') : words.show}
            </button>
          </div>
        </div>
      )}
    </>
  );
}
