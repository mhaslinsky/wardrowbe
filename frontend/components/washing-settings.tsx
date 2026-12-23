'use client';

import type { ReactNode } from 'react';
import { useTranslations } from 'next-intl';
import { useItemTypes } from '@/lib/hooks/use-items';
import { useTypeLabel } from '@/lib/hooks/use-translated-constants';
import { ITEM_ROLE } from '@/lib/generated/garment-vocabulary';
import type { LaundryMode } from '@/lib/types';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Label } from '@/components/ui/label';
import { Switch } from '@/components/ui/switch';

export const rideAlongRoles = new Set(['socks', 'neckwear', 'accessory', 'underwear']);
/** What a switch shows for a type with no stored value. */
export const countsByDefault = (type: string) => !rideAlongRoles.has(ITEM_ROLE[type]);
// The server's minimum: no setting stops these counting.
const fixedRoles = new Set(['base_top', 'bottom', 'suit', 'full_body', 'footwear']);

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

  return (
    <Card>
      <CardHeader>
        <CardTitle>{translate('washing.title')}</CardTitle>
        <CardDescription>{translate('washing.description')}</CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        {isLoading ? <p>{translate('washing.loading')}</p> : isError ? (
          <p role="alert">{translate('washing.error')}</p>
        ) : ownedTypes.length === 0 ? <p>{translate('washing.empty')}</p> : (
          <div className="grid gap-x-8 gap-y-4 sm:grid-cols-2 lg:grid-cols-3">
            {ownedTypes.map(({ type }) => (
              <div key={type} className="flex flex-wrap items-center gap-3">
                <Label htmlFor={`wash-${type}`} className="min-w-24">{typeLabel(type)}</Label>
                <select
                  aria-label={translate('washing.laundryMode', { type: typeLabel(type) })}
                  className="h-10 rounded-md border bg-background px-3 text-sm"
                  value={modes[type] ?? 'count'}
                  onChange={(event) => onModeChange({ ...modes, [type]: event.target.value === 'manual' ? 'manual' : 'count' })}
                >
                  <option value="count">{translate('washing.countWears')}</option>
                  <option value="manual">{translate('washing.markManually')}</option>
                </select>
                <select
                  id={`wash-${type}`}
                  className="h-10 rounded-md border bg-background px-3 text-sm"
                  value={values[type] ?? defaults[type]}
                  disabled={modes[type] === 'manual'}
                  onChange={(event) => onChange({ ...values, [type]: Number(event.target.value) })}
                >
                  {Array.from({ length: 30 }, (_, index) => index + 1).map((count) => (
                    <option key={count} value={count}>{count}</option>
                  ))}
                  <option value={999}>{translate('washing.never')}</option>
                </select>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  disabled={modes[type] === 'manual' || values[type] === undefined}
                  onClick={() => {
                    const next = { ...values };
                    delete next[type];
                    onChange(next);
                  }}
                >
                  {translate('washing.reset')}
                </Button>
                <div className="flex w-full items-center gap-2">
                  <Switch
                    id={`outfit-identity-${type}`}
                    aria-label={translate('washing.countsTowardOutfitForType', { type: typeLabel(type) })}
                    checked={fixedRoles.has(ITEM_ROLE[type]) || (identityTypes[type] ?? countsByDefault(type))}
                    disabled={switchesLocked || fixedRoles.has(ITEM_ROLE[type])}
                    onCheckedChange={(counts) => onIdentityTypeChange({ ...identityTypes, [type]: counts })}
                  />
                  <Label htmlFor={`outfit-identity-${type}`}>{translate('washing.countsTowardOutfit')}</Label>
                  {fixedRoles.has(ITEM_ROLE[type]) && (
                    <span className="text-xs text-muted-foreground">{translate('counting.fixed')}</span>
                  )}
                </div>
              </div>
            ))}
          </div>
        )}
        {children}
      </CardContent>
    </Card>
  );
}
