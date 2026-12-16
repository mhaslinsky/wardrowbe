'use client';

import { useTranslations } from 'next-intl';
import { useItemTypes } from '@/lib/hooks/use-items';
import { useTypeLabel } from '@/lib/hooks/use-translated-constants';
import type { LaundryMode } from '@/lib/types';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Label } from '@/components/ui/label';

interface WashingSettingsProps {
  values: Record<string, number>;
  defaults: Record<string, number>;
  modes: Record<string, LaundryMode>;
  onChange: (values: Record<string, number>) => void;
  onModeChange: (modes: Record<string, LaundryMode>) => void;
}

export function WashingSettings({ values, defaults, modes, onChange, onModeChange }: WashingSettingsProps) {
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
              </div>
            ))}
          </div>
        )}
      </CardContent>
    </Card>
  );
}
