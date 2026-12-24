import { cn } from '@/lib/utils';

export function WordRow({ label, words, current, onChoose }: {
  label: string;
  words: { key: string; name: string; disabled?: boolean }[];
  current: string;
  onChoose: (key: string) => void;
}) {
  return (
    <div role="group" aria-label={label} className="-mx-2 flex overflow-x-auto [scrollbar-width:none]">
      {words.map((word) => (
        <button
          key={word.key}
          type="button"
          aria-pressed={current === word.key}
          disabled={word.disabled}
          onClick={() => onChoose(word.key)}
          className={cn(
            'flex min-h-11 min-w-11 shrink-0 items-center justify-center px-2 text-label uppercase disabled:opacity-40',
            current === word.key ? 'font-bold text-highlight' : 'text-muted-foreground',
          )}
        >
          <span className={cn('border-b-2 pb-[3px] pt-1', current === word.key ? 'border-current' : 'border-transparent')}>
            {word.name}
          </span>
        </button>
      ))}
    </div>
  );
}
