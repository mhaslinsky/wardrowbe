import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import type { ReactNode } from 'react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { AbstractIntlMessages } from 'next-intl';
import { OutfitPreview } from '@/components/outfit-preview';
import { PreviewPhotoSettings } from '@/components/preview-photo-settings';
import { LightboxProvider } from '@/lib/lightbox-context';
import type { Preferences } from '@/lib/types';
import common from '@/messages/en/common.json';
import outfits from '@/messages/en/outfits.json';
import settings from '@/messages/en/settings.json';

vi.mock('sonner', () => ({ toast: { error: vi.fn() } }));
vi.mock('next-intl', async (original) => {
  const actual = await original<typeof import('next-intl')>();
  return { ...actual, useTranslations: (namespace?: string) =>
    actual.createTranslator<AbstractIntlMessages, string>({ locale: 'en', namespace, messages: { settings, outfits, common } }) };
});

type Stored = Preferences['preview_preferences'];
const picture = { image_url: '/full.jpg', medium_url: '/m.jpg', stale: false, created_at: 'now', comment: '' };
let client: QueryClient;
let stored: Stored;
let hasPicture: boolean;
let drawStatus: number;
let preferencesStatus: number;
let patches: Stored[];
let draws: unknown[];
const reply = (data: unknown, status = 200) => ({ ok: status < 400, status, json: async () => data }) as Response;
const wrapper = ({ children }: { children: ReactNode }) => <QueryClientProvider client={client}><LightboxProvider>{children}</LightboxProvider></QueryClientProvider>;

beforeEach(() => {
  client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  stored = { lines: ['Look happy'], tuck: 'outfit', pose: 'walking', rev: 'one' };
  hasPicture = true; drawStatus = 200; preferencesStatus = 200; patches = []; draws = [];
  vi.mocked(fetch).mockReset().mockImplementation(async (url, options) => {
    if (options?.method === 'PATCH') {
      const sent = JSON.parse(String(options.body)).preview_preferences;
      patches.push(sent);
      if (sent.rev !== stored.rev) return reply({ detail: 'Preferences changed' }, 409);
      stored = { ...sent, rev: `${stored.rev}+` };
    }
    if (String(url).endsWith('/preferences')) return reply({ preview_preferences: stored }, preferencesStatus);
    if (String(url).includes('/outfits/')) {
      if (options?.method !== 'POST') return hasPicture ? reply(picture) : reply({ detail: 'NO_PREVIEW' }, 404);
      draws.push(options.body ? JSON.parse(String(options.body)) : undefined);
      return reply(drawStatus < 400 ? picture : { detail: 'PREVIEW_FAILED' }, drawStatus);
    }
    return reply({ detail: 'NO_PREVIEW_PHOTO' }, 404);
  });
});
afterEach(() => { client.clear(); });

const poseField = () => screen.findByRole('combobox', { name: 'Pose' });
const redrawDialog = () => within(screen.getByRole('dialog'));
async function openRedraw() {
  fireEvent.click(await screen.findByRole('button', { name: 'Redraw' }));
  await waitFor(async () => expect(await poseField()).toBeEnabled());
}

it('starts a redraw on the saved pose and draws one picture in another, leaving the setting', async () => {
  render(<OutfitPreview outfitId="one" cardImageIsPreview={false} />, { wrapper });
  await openRedraw();
  expect(await poseField()).toHaveDisplayValue('Walking');
  expect(within(await poseField()).getAllByRole('option').map((option) => option.textContent)).toEqual(
    ['Surprise me', 'Casual', 'Hands in pockets', 'Arms relaxed', 'Walking', 'Power stance', 'Adjusting a cuff']);
  fireEvent.change(await poseField(), { target: { value: 'power' } });
  fireEvent.click(redrawDialog().getByRole('button', { name: 'Redraw' }));
  await waitFor(() => expect(draws).toEqual([{ note: '', pose: 'power' }]));
  await openRedraw();
  expect(await poseField()).toHaveDisplayValue('Walking');
  fireEvent.click(redrawDialog().getByRole('button', { name: 'Redraw' }));
  await waitFor(() => expect(draws).toEqual([{ note: '', pose: 'power' }, { note: '', pose: 'walking' }]));
  expect(patches).toEqual([]);
});

it('keeps the chosen pose when a redraw with a note fails', async () => {
  drawStatus = 502;
  render(<OutfitPreview outfitId="one" cardImageIsPreview={false} />, { wrapper });
  await openRedraw();
  fireEvent.change(await poseField(), { target: { value: 'casual' } });
  fireEvent.change(screen.getByRole('textbox'), { target: { value: 'Longer hem' } });
  fireEvent.click(redrawDialog().getByRole('button', { name: 'Redraw' }));
  expect(await screen.findByRole('dialog')).toBeVisible();
  await waitFor(() => expect(draws).toHaveLength(1));
  expect(await poseField()).toHaveDisplayValue('Casual');
});

it('leaves the pose to the server when the setting could not be read', async () => {
  preferencesStatus = 503;
  render(<OutfitPreview outfitId="one" cardImageIsPreview={false} />, { wrapper });
  fireEvent.click(await screen.findByRole('button', { name: 'Redraw' }));
  await waitFor(() => expect(client.getQueryState(['preferences'])?.status).toBe('error'));
  expect(await poseField()).toBeDisabled();
  expect(await poseField()).toHaveDisplayValue('');
  fireEvent.click(redrawDialog().getByRole('button', { name: 'Redraw' }));
  await waitFor(() => expect(draws).toEqual([{ note: '' }]));
});

it('leaves the pose of a first picture to the saved setting', async () => {
  hasPicture = false;
  render(<OutfitPreview outfitId="one" cardImageIsPreview={false} />, { wrapper });
  fireEvent.click(await screen.findByRole('button', { name: 'See it on me' }));
  await waitFor(() => expect(draws).toEqual([undefined]));
});

it('saves the pose setting with the other preferences', async () => {
  render(<PreviewPhotoSettings />, { wrapper });
  expect(await poseField()).toHaveDisplayValue('Walking');
  fireEvent.change(await poseField(), { target: { value: 'surprise' } });
  fireEvent.click(screen.getByRole('button', { name: 'Save preview preferences' }));
  await waitFor(() => expect(patches).toEqual([{ lines: ['Look happy'], tuck: 'outfit', pose: 'surprise', rev: 'one' }]));
  await waitFor(async () => expect(await poseField()).toHaveDisplayValue('Surprise me'));
});

it('shows a pose saved elsewhere before saving an open edit over it', async () => {
  render(<PreviewPhotoSettings />, { wrapper });
  fireEvent.change(await screen.findByLabelText('Shirts'), { target: { value: 'tucked' } });
  stored = { ...stored, pose: 'power', rev: 'two' };
  fireEvent.click(screen.getByRole('button', { name: 'Save preview preferences' }));
  expect(await screen.findByText('List changed. Check it and save again.')).toBeVisible();
  expect(await poseField()).toHaveDisplayValue('Power stance');
  fireEvent.click(screen.getByRole('button', { name: 'Save preview preferences' }));
  await waitFor(() => expect(stored).toMatchObject({ tuck: 'tucked', pose: 'power' }));
});

it('keeps a pose edited here when the list changed elsewhere', async () => {
  render(<PreviewPhotoSettings />, { wrapper });
  fireEvent.change(await poseField(), { target: { value: 'casual' } });
  stored = { ...stored, lines: ['Look happy', 'Relax the hands'], rev: 'two' };
  fireEvent.click(screen.getByRole('button', { name: 'Save preview preferences' }));
  expect(await screen.findByText('List changed. Check it and save again.')).toBeVisible();
  expect(await poseField()).toHaveDisplayValue('Casual');
});
