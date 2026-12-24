'use client';

import { useState } from 'react';
import { ChevronDown, ChevronUp, Loader2, Plus, Trash2 } from 'lucide-react';
import { useTranslations } from 'next-intl';
import { FIELD, SettingsPart, SettingsRow, SWITCH, WORD_BUTTON } from '@/components/settings/rows';
import { Input } from '@/components/ui/input';
import { Switch } from '@/components/ui/switch';
import type { PreferenceFields } from '@/lib/hooks/use-preference-fields';
import { useTestAIEndpoint } from '@/lib/hooks/use-preferences';
import type { AIEndpoint } from '@/lib/types';
import { cn } from '@/lib/utils';

const ICON_BUTTON = 'flex h-11 w-11 shrink-0 items-center justify-center disabled:opacity-30';

// Kept out of the catalogs because model names are example input, identical in every locale.
const EXAMPLE_VISION_MODEL = 'moondream';
const EXAMPLE_TEXT_MODEL = 'phi3:mini';

interface EndpointTestResult {
  status: 'connected' | 'error' | 'testing' | null;
  models?: string[];
  visionModels?: string[];
  textModels?: string[];
  error?: string;
}

const SHOWN_MODELS = 3;

/** The first few model names. A longer list opens in full with a tap. */
function ModelList({ models, label }: { models: string[]; label: (names: string) => string }) {
  const [open, setOpen] = useState(false);
  if (models.length <= SHOWN_MODELS) return <p className="break-words">{label(models.join(', '))}</p>;
  return (
    <button type="button" aria-expanded={open} className="flex min-h-11 w-full items-center justify-between gap-2 text-left" onClick={() => setOpen(!open)}>
      <span className="min-w-0 break-words">{label(open ? models.join(', ') : `${models.slice(0, SHOWN_MODELS).join(', ')}...`)}</span>
      <ChevronDown aria-hidden="true" className={cn('h-4 w-4 shrink-0', open && 'rotate-180')} />
    </button>
  );
}

export function AIEndpointSettings({ preferences }: { preferences: PreferenceFields }) {
  const t = useTranslations('settings');
  const common = useTranslations('common');
  const { values, updateField, saveStagedField } = preferences;
  const endpoints = values.ai_endpoints || [];
  const testEndpoint = useTestAIEndpoint();
  const [endpointTests, setEndpointTests] = useState<Record<number, EndpointTestResult>>({});

  const handleTestEndpoint = async (index: number, url: string) => {
    setEndpointTests((prev) => ({ ...prev, [index]: { status: 'testing' } }));
    try {
      const result = await testEndpoint.mutateAsync(url);
      setEndpointTests((prev) => ({
        ...prev,
        [index]: {
          status: result.status,
          models: result.available_models,
          visionModels: result.vision_models,
          textModels: result.text_models,
          error: result.error,
        },
      }));
    } catch {
      setEndpointTests((prev) => ({
        ...prev,
        [index]: { status: 'error', error: t('aiEndpoints.testFailed') },
      }));
    }
  };

  const change = (index: number, patch: Partial<AIEndpoint>, save = true) =>
    updateField('ai_endpoints', endpoints.map((endpoint, position) => position === index ? { ...endpoint, ...patch } : endpoint), save);

  const moveUp = (index: number) => {
    const updated = [...endpoints];
    [updated[index - 1], updated[index]] = [updated[index], updated[index - 1]];
    updateField('ai_endpoints', updated);
  };

  const remove = (index: number) => {
    updateField('ai_endpoints', endpoints.filter((_, position) => position !== index));
    setEndpointTests((previous) => {
      const next = { ...previous };
      delete next[index];
      return next;
    });
  };

  return (
    <SettingsPart title={t('aiEndpoints.title')} hint={endpoints.length ? t('aiEndpoints.order') : t('aiEndpoints.noEndpoints')}>
      {endpoints.map((endpoint, index) => {
        const test = endpointTests[index];
        const name = endpoint.name || `Endpoint ${index + 1}`;
        return (
          <div key={index} role="group" aria-label={name} className="pb-6">
            <div className="flex min-h-14 items-center border-b">
              <span className="min-w-0 flex-1 truncate text-text font-semibold">{name}</span>
              <button type="button" className={ICON_BUTTON} aria-label={t('aiEndpoints.moveUp')} disabled={index === 0} onClick={() => moveUp(index)}>
                <ChevronUp aria-hidden="true" className="h-4 w-4" />
              </button>
              <button type="button" className={ICON_BUTTON} aria-label={t('aiEndpoints.moveDown')} disabled={index === endpoints.length - 1} onClick={() => moveUp(index + 1)}>
                <ChevronDown aria-hidden="true" className="h-4 w-4" />
              </button>
              <button type="button" className={cn(ICON_BUTTON, 'text-destructive')} aria-label={common('remove')} onClick={() => remove(index)}>
                <Trash2 aria-hidden="true" className="h-4 w-4" />
              </button>
              <Switch className={cn(SWITCH, 'ml-2')} aria-label={t('aiEndpoints.active')} checked={endpoint.enabled} onCheckedChange={(checked) => change(index, { enabled: checked })} />
            </div>
            {([
              ['name', 'name', t('aiEndpoints.placeholders.name')],
              ['url', 'url', 'http://localhost:11434/v1'],
              ['vision_model', 'visionModel', EXAMPLE_VISION_MODEL],
              ['text_model', 'textModel', EXAMPLE_TEXT_MODEL],
            ] as const).map(([field, label, placeholder]) => (
              <SettingsRow key={field} label={t(`aiEndpoints.fields.${label}`)} htmlFor={`endpoint-${index}-${field}`}>
                <Input
                  id={`endpoint-${index}-${field}`}
                  className={cn(FIELD, 'min-w-0 flex-1')}
                  value={endpoint[field]}
                  data-posthog-secret={field === 'url' ? true : undefined}
                  onBlur={() => saveStagedField('ai_endpoints')}
                  onChange={(event) => change(index, { [field]: event.target.value }, false)}
                  placeholder={placeholder}
                />
              </SettingsRow>
            ))}
            <div className="flex min-h-14 flex-wrap items-center justify-between gap-x-4 border-b py-1">
              <button type="button" className={WORD_BUTTON} onClick={() => handleTestEndpoint(index, endpoint.url)} disabled={test?.status === 'testing' || !endpoint.url}>
                {test?.status === 'testing' && <Loader2 aria-hidden="true" className="h-4 w-4 animate-spin" />}
                {t('aiEndpoints.testConnection')}
              </button>
              {test?.status === 'connected' && <span role="status" className="text-sm text-success">{t('aiEndpoints.connected')}</span>}
              {test?.status === 'error' && <span role="alert" className="min-w-0 break-words text-sm text-danger">{test.error || t('aiEndpoints.error')}</span>}
              {test?.status === 'connected' && test.models && (
                <div className="w-full space-y-1 pb-2 text-sm text-muted-foreground">
                  <p>{t('aiEndpoints.modelsAvailable', { count: test.models.length })}</p>
                  {!!test.visionModels?.length && <ModelList models={test.visionModels} label={(models) => t('aiEndpoints.visionModels', { models })} />}
                  {!!test.textModels?.length && <ModelList models={test.textModels} label={(models) => t('aiEndpoints.textModels', { models })} />}
                </div>
              )}
            </div>
          </div>
        );
      })}
      <button
        type="button"
        className={cn(WORD_BUTTON, 'mt-1')}
        onClick={() => updateField('ai_endpoints', [...endpoints, {
          name: `Endpoint ${endpoints.length + 1}`,
          url: 'http://localhost:11434/v1',
          vision_model: EXAMPLE_VISION_MODEL,
          text_model: EXAMPLE_TEXT_MODEL,
          enabled: true,
        }])}
      >
        <Plus aria-hidden="true" className="h-4 w-4" />
        {t('aiEndpoints.addEndpoint')}
      </button>
    </SettingsPart>
  );
}
