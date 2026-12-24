'use client';

import type { ReactNode } from 'react';
import { useTranslations } from 'next-intl';
import { useItemTypes } from '@/lib/hooks/use-items';
import { useTypeLabel } from '@/lib/hooks/use-translated-constants';
import { ITEM_ROLE } from '@/lib/generated/garment-vocabulary';
import type { LaundryMode } from '@/lib/types';
import { HEADING, SWITCH } from '@/components/settings/rows';
import { Label } from '@/components/ui/label';
import { Switch } from '@/components/ui/switch';
import { cn } from '@/lib/utils';

export const rideAlongRoles = new Set(['socks', 'neckwear', 'accessory', 'underwear']);
/** What a switch shows for a type with no stored value. */
export const countsByDefault = (type: string) => !rideAlongRoles.has(ITEM_ROLE[type]);
// The server's minimum: no setting stops these counting.
const fixedRoles = new Set(['base_top', 'bottom', 'suit', 'full_body', 'footwear']);

const COLUMNS = 'grid grid-cols-[minmax(0,1fr)_7.125rem_4.5rem_2.75rem] items-center gap-x-1 min-[400px]:grid-cols-[minmax(0,1fr)_7.5rem_4.5rem_2.75rem] min-[400px]:gap-x-1.5 sm:grid-cols-[minmax(0,1fr)_10rem_6rem_6rem] sm:gap-x-4';
const PICKER = 'h-11 w-full min-w-0 bg-background text-text disabled:text-muted-foreground';

interface WashingSettingsProps {
  values: Record<string, number>;
  defaults: Record<string, number>;
  modes: Record<string, LaundryMode>;
  identityTypes: Record<string, boolean>;
  onChange: (values: Record<string, number>) => void;
  onModeChange: (modes: Record<string, LaundryMode>) => void;
  onIdentityTypeChange: (identityTypes: Record<string, boolean>) => void;
  switchesLocked?: boolean;
  children?: ReactNode;
}

export function WashingSettings({
  values, defaults, modes, identityTypes, onChange, onModeChange, onIdentityTypeChange, switchesLocked, children,
}: WashingSettingsProps) {
  const translate = useTranslations('settings');
  const typeLabel = useTypeLabel();
  const { data: types, isLoading, isError } = useItemTypes();
  const ownedTypes = types?.filter(({ type }) => type in defaults) ?? [];
  const isFixed = (type: string) => fixedRoles.has(ITEM_ROLE[type]);

  if (isLoading) return <p>{translate('washing.loading')}</p>;
  if (isError) return <p role="alert">{translate('washing.error')}</p>;
  if (ownedTypes.length === 0) return <p>{translate('washing.empty')}</p>;
  return (
    <div className="space-y-2">
      <div className="space-y-1 text-sm text-muted-foreground">
        <p>{translate('washing.outfitHint')}</p>
        {ownedTypes.some(({ type }) => isFixed(type)) && <p id="washing-fixed">{translate('counting.fixed')}</p>}
      </div>
      <div>
        {/* Every control names itself, so these headings are for the eye only. */}
        <div aria-hidden="true" className={cn(COLUMNS, HEADING, 'sticky top-[calc(2.75rem+env(safe-area-inset-top))] z-20 border-b bg-background py-2 max-sm:tracking-normal lg:top-[6.75rem]')}>
          <span />
          <span className="pl-1">{translate('washing.columns.mode')}</span>
          <span className="pl-1">{translate('washing.columns.wears')}</span>
          <span className="text-right">{translate('washing.columns.outfit')}</span>
        </div>
        {ownedTypes.map(({ type }) => {
          const manual = modes[type] === 'manual';
          return (
            <div key={type} data-type={type} className={cn(COLUMNS, 'min-h-14 border-b')}>
              <div className="min-w-0 py-2">
                <Label htmlFor={`wash-${type}`} className="break-words text-text font-normal leading-tight">{typeLabel(type)}</Label>
                {values[type] !== undefined && (
                  <button
                    type="button"
                    className="-mb-2 block min-h-11 pr-2 text-sm text-highlight disabled:text-muted-foreground"
                    disabled={manual}
                    onClick={(event) => {
                      // This button goes away with the reset, so focus moves to the row's first control.
                      event.currentTarget.closest<HTMLElement>('[data-type]')?.querySelector('select')?.focus();
                      const next = { ...values };
                      delete next[type];
                      onChange(next);
                    }}
                  >
                    {translate('washing.reset')}
                  </button>
                )}
              </div>
              <select
                aria-label={translate('washing.laundryMode', { type: typeLabel(type) })}
                className={PICKER}
                value={modes[type] ?? 'count'}
                onChange={(event) => onModeChange({ ...modes, [type]: event.target.value === 'manual' ? 'manual' : 'count' })}
              >
                <option value="count">{translate('washing.countWears')}</option>
                <option value="manual">{translate('washing.markManually')}</option>
              </select>
              <select
                id={`wash-${type}`}
                className={PICKER}
                value={values[type] ?? defaults[type]}
                disabled={manual}
                onChange={(event) => onChange({ ...values, [type]: Number(event.target.value) })}
              >
                {Array.from({ length: 30 }, (_, index) => index + 1).map((count) => (
                  <option key={count} value={count}>{count}</option>
                ))}
                <option value={999}>{translate('washing.never')}</option>
              </select>
              <Switch
                // Only a switch that always counts is grayed out, as the text above says.
                className={cn(SWITCH, 'justify-self-end', !isFixed(type) && 'disabled:opacity-100')}
                aria-label={translate('washing.countsTowardOutfitForType', { type: typeLabel(type) })}
                aria-describedby={isFixed(type) ? 'washing-fixed' : undefined}
                checked={isFixed(type) || (identityTypes[type] ?? countsByDefault(type))}
                disabled={switchesLocked || isFixed(type)}
                onCheckedChange={(counts) => onIdentityTypeChange({ ...identityTypes, [type]: counts })}
              />
            </div>
          );
        })}
      </div>
      {children}
    </div>
  );
}
