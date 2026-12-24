'use client';

import { useId, useState } from 'react';
import { flushSync } from 'react-dom';
import { ChevronDown } from 'lucide-react';
import { useTranslations } from 'next-intl';
import { WIDE_FIELD, WORD_BUTTON } from '@/components/settings/rows';
import { Input } from '@/components/ui/input';
import { cn } from '@/lib/utils';

/** Brand entries as closed rows that open to their fields. Give it a new `key` when other entries are loaded. */
export function FitEntryList<Entry extends { brand: string; line: string }>({ title, add, entries, blank, detail, isRequired, onChange }: {
  title: string;
  add: string;
  entries: Entry[];
  /** A new entry. Its keys are the fields, in order. */
  blank: Entry;
  /** The field shown at the right of a closed row. */
  detail: keyof Entry & string;
  isRequired: (entry: Entry, field: keyof Entry & string) => boolean;
  onChange: (entries: Entry[]) => void;
}) {
  const t = useTranslations('settings.fitProfile');
  const common = useTranslations('common');
  const id = useId();
  const [opened, setOpened] = useState<boolean[]>([]);
  const setOpen = (index: number, open: boolean) =>
    setOpened((previous) => entries.map((_, position) => position === index ? open : !!previous[position]));

  return (
    <fieldset className="min-w-0">
      <legend className="text-text font-semibold">{title}</legend>
      {entries.map((entry, index) => {
        const open = !!opened[index];
        const name = [entry.brand, entry.line].filter((part) => part.trim()).join(' ');
        return (
          <div key={index} className="border-b">
            <button type="button" aria-expanded={open} aria-controls={`${id}-${index}`} className="flex min-h-12 w-full items-center gap-3 py-2 text-left text-text" onClick={() => setOpen(index, !open)}>
              <span className={cn('min-w-0 flex-1 break-words', !name && 'text-muted-foreground')}>{name || t('brand')}</span>{' '}
              <span className="max-w-[45%] truncate text-muted-foreground">{String(entry[detail])}</span>
              <ChevronDown aria-hidden="true" className={cn('h-4 w-4 shrink-0 text-muted-foreground', open && 'rotate-180')} />
            </button>
            {/* Closed fields stay on the page: the browser checks them on Save, and one it refuses opens its row first. */}
            <div id={`${id}-${index}`} className={open ? 'grid gap-x-4 pb-2 sm:grid-cols-2' : 'hidden'} onInvalidCapture={() => flushSync(() => setOpen(index, true))}>
              {(Object.keys(blank) as (keyof Entry & string)[]).map((field) => (
                <label key={field} className="block border-t pt-2">
                  <span className="text-sm text-muted-foreground">{t(field as string)}</span>
                  <Input
                    // Clears the title that stays on top when the browser scrolls to a refused field.
                    className={cn(WIDE_FIELD, 'scroll-mt-24 lg:scroll-mt-40')}
                    required={isRequired(entry, field)}
                    maxLength={300}
                    value={String(entry[field])}
                    onChange={(event) => onChange(entries.map((other, position) => position === index ? { ...other, [field]: event.target.value } : other))}
                  />
                </label>
              ))}
              <button
                type="button"
                className={cn(WORD_BUTTON, 'col-span-full justify-self-start text-destructive')}
                onClick={() => {
                  setOpened(opened.filter((_, position) => position !== index));
                  onChange(entries.filter((_, position) => position !== index));
                }}
              >
                {common('remove')}
              </button>
            </div>
          </div>
        );
      })}
      <button
        type="button"
        className={WORD_BUTTON}
        disabled={entries.length >= 100}
        onClick={() => {
          setOpened([...entries.map((_, position) => !!opened[position]), true]);
          onChange([...entries, blank]);
        }}
      >
        {add}
      </button>
    </fieldset>
  );
}
