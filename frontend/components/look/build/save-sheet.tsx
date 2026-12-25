'use client';

import { Loader2 } from 'lucide-react';
import { useTranslations } from 'next-intl';

import { PLAN_DAYS } from '@/components/look/plan/plan-day';
import { shiftDay } from '@/components/look/week-strip';
import { DetailsPanel } from '@/components/studio/details-panel';
import { Button } from '@/components/ui/button';
import { Checkbox } from '@/components/ui/checkbox';
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import type { BuildPiece } from './pieces';

interface SaveSheetProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  editing: boolean;
  items: BuildPiece[];
  name: string;
  /** A suggested name is still on its way. */
  naming: boolean;
  occasion: string | null;
  day: string;
  worn: boolean;
  today: string;
  pending: boolean;
  /** The edit is saved as another outfit. */
  separates: boolean;
  /** The line about pieces that have left the closet. */
  lost: string | null;
  unchecked: string | null;
  checking: boolean;
  onNameChange: (name: string) => void;
  onOccasionChange: (occasion: string) => void;
  onAiMerge: (items: BuildPiece[], from: readonly BuildPiece[]) => boolean;
  onDayChange: (day: string) => void;
  onWornChange: (worn: boolean) => void;
  onSave: () => void;
  onStartOver: () => void;
}

export function SaveSheet(props: SaveSheetProps) {
  const t = useTranslations('outfits.build');
  const tn = useTranslations('outfits.new');
  const { editing, items, name, occasion, day, today, pending } = props;
  const lastDay = shiftDay(today, PLAN_DAYS);

  let missing: string | null = null;
  if (items.length === 0) missing = tn('validation.needItem');
  else if (!editing && !occasion) missing = tn('validation.needOccasion');
  else if (!editing && day > lastDay) missing = t('dayTooFar');

  return (
    <Dialog open={props.open} onOpenChange={props.onOpenChange}>
      <DialogContent className="max-h-[90dvh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle>{editing ? tn('saveChanges') : t('saveTitle')}</DialogTitle>
          <DialogDescription className="sr-only">{t('saveTitle')}</DialogDescription>
        </DialogHeader>
        {props.lost && <p role="status" className="text-label">{props.lost}</p>}
        {props.unchecked && <p role="status" className="text-label">{props.unchecked}</p>}
        <DetailsPanel
          items={items}
          name={name}
          occasion={occasion}
          hideOccasion={editing}
          naming={props.naming}
          onNameChange={props.onNameChange}
          onOccasionChange={props.onOccasionChange}
          onAiMerge={props.onAiMerge}
        />
        {!editing && (
          <div className="space-y-3">
            <div className="space-y-2">
              <Label htmlFor="build-day">{t('day')}</Label>
              <Input id="build-day" type="date" max={lastDay} value={day} onChange={(event) => props.onDayChange(event.target.value)} />
            </div>
            {day <= today && (
              <Label className="flex min-h-11 items-center gap-3">
                <Checkbox checked={props.worn} onCheckedChange={(checked) => props.onWornChange(checked === true)} />
                {t('wore')}
              </Label>
            )}
          </div>
        )}
        {props.separates && <p role="status" className="text-center text-label">{t('separates')}</p>}
        <Button className="min-h-11 w-full" disabled={!!missing || pending || props.checking} onClick={props.onSave}>
          {pending ? <Loader2 className="h-4 w-4 animate-spin" /> : editing ? tn('saveChanges') : t('save')}
        </Button>
        {missing && <p role="status" className="text-center text-label text-muted-foreground">{missing}</p>}
        {!editing && (
          <Button variant="ghost" className="min-h-11 w-full" disabled={pending} onClick={props.onStartOver}>
            {tn('draft.startFresh')}
          </Button>
        )}
      </DialogContent>
    </Dialog>
  );
}
