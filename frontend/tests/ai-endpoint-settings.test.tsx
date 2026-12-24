import { fireEvent, render, screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { AIEndpointSettings } from '@/components/settings/ai-endpoint-settings';
import type { PreferenceFields } from '@/lib/hooks/use-preference-fields';

const testEndpoint = vi.hoisted(() => vi.fn());
vi.mock('@/lib/hooks/use-preferences', () => ({ useTestAIEndpoint: () => ({ mutateAsync: testEndpoint }) }));
vi.mock('next-intl', () => ({ useTranslations: () => (key: string, values?: { models?: string }) => values?.models ?? key }));

const endpoint = { name: 'Home', url: 'http://home', vision_model: 'see', text_model: 'one', enabled: true };
const preferences = { values: { ai_endpoints: [endpoint] }, updateField: vi.fn(), saveStagedField: vi.fn() } as unknown as PreferenceFields;

it('shows every model a tested endpoint has once its short list is opened', async () => {
  testEndpoint.mockResolvedValue({
    status: 'connected', available_models: ['see', 'one', 'two', 'three', 'four'],
    vision_models: ['see'], text_models: ['one', 'two', 'three', 'four'],
  });
  render(<AIEndpointSettings preferences={preferences} />);
  fireEvent.click(screen.getByRole('button', { name: 'aiEndpoints.testConnection' }));
  const list = await screen.findByRole('button', { name: 'one, two, three...' });
  expect(list).toHaveAttribute('aria-expanded', 'false');
  fireEvent.click(list);
  expect(list).toHaveTextContent('one, two, three, four');
  expect(list).toHaveAttribute('aria-expanded', 'true');
  expect(screen.getByText('see')).toBeInTheDocument();
  expect(screen.queryByRole('button', { name: 'see' })).not.toBeInTheDocument();
});
