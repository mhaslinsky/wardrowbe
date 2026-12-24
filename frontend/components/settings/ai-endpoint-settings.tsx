'use client';

import { useState } from 'react';
import { ChevronDown, ChevronUp, Loader2, Plus, Server, Trash2 } from 'lucide-react';
import { useTranslations } from 'next-intl';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Switch } from '@/components/ui/switch';
import type { PreferenceFields } from '@/lib/hooks/use-preference-fields';
import { useTestAIEndpoint } from '@/lib/hooks/use-preferences';
import type { AIEndpoint } from '@/lib/types';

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

export function AIEndpointSettings({ preferences }: { preferences: PreferenceFields }) {
  const t = useTranslations('settings');
  const { values: formData, updateField, saveStagedField } = preferences;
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
    } catch (error) {
      setEndpointTests((prev) => ({
        ...prev,
        [index]: { status: 'error', error: t('aiEndpoints.testFailed') },
      }));
    }
  };

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <Server className="h-5 w-5" />
          {t('aiEndpoints.title')}
        </CardTitle>
        <CardDescription>
          {t('aiEndpoints.description')}
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        {(formData.ai_endpoints || []).length === 0 ? (
          <p className="text-sm text-muted-foreground">
            {t('aiEndpoints.noEndpoints')}
          </p>
        ) : (
          <div className="space-y-3">
            {(formData.ai_endpoints || []).map((endpoint, index) => (
              <div
                key={index}
                className={`border rounded-lg p-4 space-y-3 ${
                  !endpoint.enabled ? 'opacity-60 bg-muted/50' : ''
                }`}
              >
                <div className="space-y-2">
                  {/* Header row */}
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-2 min-w-0">
                      <div className="flex flex-col shrink-0">
                        <Button
                          variant="ghost"
                          size="icon"
                          className="h-5 w-5 p-0"
                          disabled={index === 0}
                          onClick={() => {
                            const updated = [...(formData.ai_endpoints || [])];
                            [updated[index - 1], updated[index]] = [updated[index], updated[index - 1]];
                            updateField('ai_endpoints', updated);
                          }}
                        >
                          <ChevronUp className="h-3 w-3" />
                        </Button>
                        <Button
                          variant="ghost"
                          size="icon"
                          className="h-5 w-5 p-0"
                          disabled={index === (formData.ai_endpoints || []).length - 1}
                          onClick={() => {
                            const updated = [...(formData.ai_endpoints || [])];
                            [updated[index], updated[index + 1]] = [updated[index + 1], updated[index]];
                            updateField('ai_endpoints', updated);
                          }}
                        >
                          <ChevronDown className="h-3 w-3" />
                        </Button>
                      </div>
                      <span className="font-medium text-sm truncate">
                        {endpoint.name || `Endpoint ${index + 1}`}
                      </span>
                    </div>
                    <div className="flex items-center gap-1 shrink-0">
                      <Switch
                        checked={endpoint.enabled}
                        onCheckedChange={(checked) => {
                          const updated = [...(formData.ai_endpoints || [])];
                          updated[index] = { ...updated[index], enabled: checked };
                          updateField('ai_endpoints', updated);
                        }}
                      />
                      <Button
                        variant="ghost"
                        size="icon"
                        className="h-7 w-7 text-destructive"
                        onClick={() => {
                          const updated = (formData.ai_endpoints || []).filter((_, i) => i !== index);
                          updateField('ai_endpoints', updated);
                          setEndpointTests((prev) => {
                            const newTests = { ...prev };
                            delete newTests[index];
                            return newTests;
                          });
                        }}
                      >
                        <Trash2 className="h-4 w-4" />
                      </Button>
                    </div>
                  </div>
                  {/* Status badges and test button */}
                  <div className="flex items-center gap-2 flex-wrap">
                    <Badge variant={endpoint.enabled ? 'default' : 'secondary'} className="text-xs">
                      {endpoint.enabled ? t('aiEndpoints.active') : t('aiEndpoints.disabled')}
                    </Badge>
                    {endpointTests[index]?.status === 'connected' && (
                      <Badge variant="outline" className="text-xs text-success border-success">
                        {t('aiEndpoints.connected')}
                      </Badge>
                    )}
                    {endpointTests[index]?.status === 'error' && (
                      <Badge variant="outline" className="text-xs text-danger border-danger">
                        {t('aiEndpoints.error')}
                      </Badge>
                    )}
                    <Button
                      variant="outline"
                      size="sm"
                      className="h-6 text-xs ml-auto"
                      onClick={() => handleTestEndpoint(index, endpoint.url)}
                      disabled={endpointTests[index]?.status === 'testing' || !endpoint.url}
                    >
                      {endpointTests[index]?.status === 'testing' ? (
                        <Loader2 className="h-3 w-3 animate-spin mr-1" />
                      ) : null}
                      {t('aiEndpoints.testConnection')}
                    </Button>
                  </div>
                </div>
                {/* Test Results */}
                {endpointTests[index]?.status === 'connected' && endpointTests[index]?.models && (
                  <div className="text-xs space-y-1 p-2 bg-success/10 rounded overflow-hidden">
                    <p className="font-medium text-success">
                      {t('aiEndpoints.modelsAvailable', { count: endpointTests[index].models?.length ?? 0 })}
                    </p>
                    {endpointTests[index].visionModels && endpointTests[index].visionModels!.length > 0 && (
                      <p className="text-success truncate" title={endpointTests[index].visionModels?.join(', ')}>
                        {t('aiEndpoints.visionModels', { models: endpointTests[index].visionModels?.slice(0, 3).join(', ') ?? '' })}
                        {(endpointTests[index].visionModels?.length || 0) > 3 && '...'}
                      </p>
                    )}
                    {endpointTests[index].textModels && endpointTests[index].textModels!.length > 0 && (
                      <p className="text-success truncate" title={endpointTests[index].textModels?.join(', ')}>
                        {t('aiEndpoints.textModels', { models: endpointTests[index].textModels?.slice(0, 3).join(', ') ?? '' })}
                        {(endpointTests[index].textModels?.length || 0) > 3 && '...'}
                      </p>
                    )}
                  </div>
                )}
                {endpointTests[index]?.status === 'error' && (
                  <div className="text-xs p-2 bg-danger/10 rounded text-danger break-words">
                    {endpointTests[index].error}
                  </div>
                )}
                <div className="grid gap-3 sm:grid-cols-2">
                  <div className="space-y-1">
                    <Label className="text-xs">{t('aiEndpoints.fields.name')}</Label>
                    <Input
                      value={endpoint.name}
                      onBlur={() => saveStagedField('ai_endpoints')}
                      onChange={(event) => {
                        const updated = [...(formData.ai_endpoints || [])];
                        updated[index] = { ...updated[index], name: event.target.value };
                        updateField('ai_endpoints', updated, false);
                      }}
                      placeholder={t('aiEndpoints.placeholders.name')}
                      className="h-8"
                    />
                  </div>
                  <div className="space-y-1">
                    <Label className="text-xs">{t('aiEndpoints.fields.url')}</Label>
                    <Input
                      value={endpoint.url}
                      data-posthog-secret
                      onBlur={() => saveStagedField('ai_endpoints')}
                      onChange={(event) => {
                        const updated = [...(formData.ai_endpoints || [])];
                        updated[index] = { ...updated[index], url: event.target.value };
                        updateField('ai_endpoints', updated, false);
                      }}
                      placeholder="http://localhost:11434/v1"
                      className="h-8"
                    />
                  </div>
                  <div className="space-y-1">
                    <Label className="text-xs">{t('aiEndpoints.fields.visionModel')}</Label>
                    <Input
                      value={endpoint.vision_model}
                      onBlur={() => saveStagedField('ai_endpoints')}
                      onChange={(event) => {
                        const updated = [...(formData.ai_endpoints || [])];
                        updated[index] = { ...updated[index], vision_model: event.target.value };
                        updateField('ai_endpoints', updated, false);
                      }}
                      placeholder={EXAMPLE_VISION_MODEL}
                      className="h-8"
                    />
                  </div>
                  <div className="space-y-1">
                    <Label className="text-xs">{t('aiEndpoints.fields.textModel')}</Label>
                    <Input
                      value={endpoint.text_model}
                      onBlur={() => saveStagedField('ai_endpoints')}
                      onChange={(event) => {
                        const updated = [...(formData.ai_endpoints || [])];
                        updated[index] = { ...updated[index], text_model: event.target.value };
                        updateField('ai_endpoints', updated, false);
                      }}
                      placeholder={EXAMPLE_TEXT_MODEL}
                      className="h-8"
                    />
                  </div>
                </div>
              </div>
            ))}
          </div>
        )}
        <div className="flex gap-2">
          <Button
            variant="outline"
            className="flex-1"
            onClick={() => {
              const newEndpoint: AIEndpoint = {
                name: `Endpoint ${(formData.ai_endpoints || []).length + 1}`,
                url: 'http://localhost:11434/v1',
                vision_model: 'moondream',
                text_model: 'phi3:mini',
                enabled: true,
              };
              updateField('ai_endpoints', [...(formData.ai_endpoints || []), newEndpoint]);
            }}
          >
            <Plus className="h-4 w-4 mr-2" />
            {t('aiEndpoints.addEndpoint')}
          </Button>

        </div>
      </CardContent>
    </Card>
  );
}
