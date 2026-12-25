'use client';

import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { Undo2 } from 'lucide-react';
import { useLocale, useTranslations } from 'next-intl';
import { useEffect, useId, useRef, useState } from 'react';
import { ActionBar } from '@/components/look/action-bar';
import { GridProblem } from '@/components/look/list-grid';
import { cardProps, Heading } from '@/components/look/outfit-stage';
import { clothesClass } from '@/components/look/tile';
import { flickKey, useFlick, type Side } from '@/components/look/use-flick';
import { useTapGuard } from '@/components/look/use-tap-guard';
import { SettingsScreen } from '@/components/settings/settings-screen';
import { Button } from '@/components/ui/button';
import { ApiError } from '@/lib/api';
import { garmentImageUrl } from '@/lib/garment-image';
import { useAnswerClearOut, useClearOut, useUndoClearOut, type ClearOutAnswer, type ClearOutDeck, type ClearOutReason } from '@/lib/hooks/use-clear-out';
import { useTypeLabel } from '@/lib/hooks/use-translated-constants';
import { MORE } from '@/lib/places';
import type { Item } from '@/lib/types';
import { cn, formatDate } from '@/lib/utils';

/** The card itself, the reasons for No, or what to do after the last two of them. */
type Step = 'card' | 'why' | ClearOutReason;

const REASON_WORDS = { doesnt_fit: 'doesntFit', not_my_style: 'notMyStyle' } as const;
const DATE: Intl.DateTimeFormatOptions = { year: 'numeric', month: 'short', day: 'numeric' };

function Picture({ item }: { item: Item }) {
  const typeLabel = useTypeLabel();
  const source = garmentImageUrl(item, 'detail');
  return (
    <div className="flex h-full items-center justify-center bg-plate p-3 text-plate-foreground">
      {source ? (
        // eslint-disable-next-line @next/next/no-img-element
        <img src={source} alt="" draggable={false} className={cn(clothesClass(source), 'h-full w-full object-contain mix-blend-multiply')} />
      ) : typeLabel(item.type)}
    </div>
  );
}

function Deck({ deck }: { deck: ClearOutDeck }) {
  const t = useTranslations('wardrobe.clearOut');
  const day = useTranslations('outfits.day');
  const build = useTranslations('outfits.build');
  const nav = useTranslations('nav');
  const common = useTranslations('common');
  const locale = useLocale();
  const typeLabel = useTypeLabel();
  const router = useRouter();
  const save = useAnswerClearOut();
  const undo = useUndoClearOut();
  const [answered, setAnswered] = useState<string[]>([]);
  const [gone, setGone] = useState<string[]>([]);
  const [step, setStep] = useState<Step>('card');
  const [notice, setNotice] = useState('');
  // Set immediately, before the request reports that it is running.
  const [sending, setSending] = useState<{ side?: Side } | null>(null);
  const [lean, setLean] = useState<Side | null>(null);
  const focusDue = useRef(false);
  const focusPlace = useRef<HTMLElement | null>(null);
  const nameId = useId();
  const questionId = useId();

  const [current, next] = deck.pieces.filter(({ item }) => !answered.includes(item.id) && !gone.includes(item.id));
  const busy = !!sending;
  const away = sending?.side;
  const shown = away && next ? next : current;
  const onCard = !!current && step === 'card';
  const tapGuard = useTapGuard(`${current?.item.id}:${step}`);
  const nameOf = (item: Item) => item.name || typeLabel(item.type);
  const last = answered[answered.length - 1];

  // The pressed button is removed or disabled after each step, so the focus moves to the current question.
  useEffect(() => {
    if (!focusDue.current || busy) return;
    focusDue.current = false;
    focusPlace.current?.focus({ preventScroll: true });
  });

  const go = (to: Step) => {
    focusDue.current = true;
    setNotice('');
    setStep(to);
  };

  const begin = (side?: Side) => {
    focusDue.current = true;
    setNotice('');
    setSending({ side });
  };

  const settle = (message: string) => {
    setSending(null);
    setNotice(message);
  };

  const leave = (id: string) => {
    setGone((ids) => [...ids, id]);
    settle(build('gone', { names: deck.pieces.filter(({ item }) => item.id === id).map(({ item }) => nameOf(item)).join() }));
  };

  const answer = (choice: ClearOutAnswer, side?: Side) => {
    if (busy || !current) return;
    const { item } = current;
    begin(side);
    // These callbacks do not run after leaving the page, so a late save opens nothing.
    save.mutate({ id: item.id, answer: choice }, {
      onSuccess: () => {
        if (choice.outcome === 'wear_more') return router.push(`/dashboard/suggest?item=${item.id}`);
        setAnswered((ids) => [...ids, item.id]);
        setStep('card');
        settle(choice.outcome === 'sell' || choice.outcome === 'donate' ? t('archived') : t('saved'));
      },
      onError: (error) => {
        // Deleted or archived elsewhere: no answer can be saved, so the card would stay for good.
        if (!(error instanceof ApiError && [404, 409].includes(error.status))) return settle(day('failed'));
        setStep('card');
        leave(item.id);
      },
    });
  };

  const takeBack = () => {
    if (busy || !last) return;
    begin();
    undo.mutate(last, {
      onSuccess: () => {
        setAnswered((ids) => ids.filter((id) => id !== last));
        settle(day('undone'));
      },
      onError: (error) => {
        if (!(error instanceof ApiError && error.status === 404)) return settle(day('failed'));
        setAnswered((ids) => ids.filter((id) => id !== last));
        leave(last);
      },
    });
  };

  // `id` is the card the person saw: a drag can end after another input has answered it.
  const flick = (side: Side, id: string) => {
    if (busy || !onCard || id !== current.item.id) return;
    if (side === 'no') go('why');
    else answer({ outcome: 'keep' }, 'yes');
  };

  const { moved, handlers } = useFlick({ target: current?.item.id, enabled: onCard && !busy, onFlick: flick, onLean: setLean });

  const choices: { label: string; choose: () => void }[] = step === 'why' ? [
    { label: t('iWearIt'), choose: () => answer({ outcome: 'not_logged' }) },
    { label: t('saving'), choose: () => answer({ outcome: 'saving' }) },
    { label: t('doesntFit'), choose: () => go('doesnt_fit') },
    { label: t('notMyStyle'), choose: () => go('not_my_style') },
  ] : step === 'card' ? [] : (['sell', 'donate', 'keep'] as const).map((outcome) => ({
    label: t(outcome), choose: () => answer({ outcome, reason: step }),
  }));

  const since = shown && [shown.added_on, deck.log_since ?? ''].sort()[1];

  return (
    <div {...tapGuard} className="flex h-[calc(100dvh-var(--dock)-6.75rem-env(safe-area-inset-top))] min-h-[24rem] flex-col gap-2 lg:h-[calc(100dvh-14.5rem)]">
      <p role="status" className="min-h-6 shrink-0 text-text">{notice}</p>
      <div className="flex min-h-0 flex-1 flex-col gap-3 lg:flex-row lg:gap-10">
        {current && (
          <section
            {...handlers}
            ref={(element) => { if (element && onCard) focusPlace.current = element; }}
            data-picture
            aria-labelledby={nameId}
            tabIndex={onCard ? 0 : -1}
            aria-keyshortcuts={onCard ? 'ArrowLeft ArrowRight' : undefined}
            onDragStart={(event) => event.preventDefault()}
            onKeyDown={(event) => {
              const side = onCard && !busy && flickKey(event);
              if (side) flick(side, current.item.id);
            }}
            className={cn('relative min-h-0 flex-1 overflow-hidden bg-plate', onCard && 'touch-pan-y touch-pinch-zoom select-none')}
          >
            {next && (
              <div key={`next:${next.item.id}`} aria-hidden="true" className={cn('absolute inset-0', moved === null && !away && 'invisible')}>
                <Picture item={next.item} />
              </div>
            )}
            <div key={current.item.id} data-card {...cardProps(away, away ? null : moved)}>
              <Picture item={current.item} />
              <Heading lean={away ? null : lean} no={t('no')} yes={t('keep')} />
            </div>
          </section>
        )}
        <div className={cn('flex shrink-0 flex-col gap-2 lg:w-96 lg:gap-4', shown && 'lg:justify-center')}>
          {shown ? (
            <h2 id={nameId} className="line-clamp-2 break-words text-title">{nameOf(shown.item)}</h2>
          ) : (
            <div ref={(element) => { if (element) focusPlace.current = element; }} tabIndex={-1} className="space-y-2">
              <p className="text-text">{t('left', { count: Math.max(0, deck.total - deck.pieces.length) })}</p>
              <Link href="/dashboard/wardrobe" className="flex min-h-11 w-fit items-center font-title text-action uppercase underline underline-offset-4">{nav('closet')}</Link>
            </div>
          )}
          {onCard && since && (
            <>
              <p className="text-text text-muted-foreground">{t('noWear', { date: formatDate(since, locale, DATE) })}</p>
              <Button variant="outline" className="min-h-11 w-full" disabled={busy} onClick={() => answer({ outcome: 'wear_more' })}>{t('wearMore')}</Button>
            </>
          )}
          {step !== 'card' && (
            <div key={step} ref={(element) => { if (element) focusPlace.current = element; }} role="group" aria-labelledby={questionId} tabIndex={-1} className="space-y-2 outline-none">
              <p id={questionId} className="text-text text-muted-foreground">{step === 'why' ? t('why') : t(REASON_WORDS[step])}</p>
              <div className="grid grid-cols-2 gap-2">
                {choices.map(({ label, choose }) => (
                  <Button key={label} variant="outline" className="h-auto min-h-14 whitespace-normal odd:last:col-span-2" disabled={busy} onClick={choose}>{label}</Button>
                ))}
              </div>
            </div>
          )}
          {onCard || step !== 'card' || last ? (
            <ActionBar
              flicked
              className="lg:static lg:border-b"
              first={step !== 'card'
                ? { label: common('back'), of: `${current?.item.id}:${step}`, onClick: () => go(step === 'why' ? 'card' : 'why'), disabled: busy }
                : current && { label: t('no'), of: current.item.id, onClick: () => flick('no', current.item.id), disabled: busy, main: lean === 'no' }}
              middle={step === 'card' && last ? {
                label: <><Undo2 aria-hidden="true" className="h-4 w-4" />{day('undo')}</>, of: last, onClick: takeBack, disabled: busy, accent: true,
              } : undefined}
              second={onCard ? { label: t('keep'), of: current.item.id, onClick: () => flick('yes', current.item.id), disabled: busy, main: lean !== 'no' } : undefined}
            />
          ) : null}
        </div>
      </div>
    </div>
  );
}

export function ClearOut() {
  const t = useTranslations('wardrobe.clearOut');
  const common = useTranslations('common');
  const { data, isError } = useClearOut();
  let content = <p role="status">{common('loading')}</p>;
  if (data) content = data.pieces.length ? <Deck deck={data} /> : <p>{t('empty')}</p>;
  else if (isError) content = <GridProblem message={t('loadFailed')} />;
  return <SettingsScreen place="clearOut" back={MORE} wide>{content}</SettingsScreen>;
}
