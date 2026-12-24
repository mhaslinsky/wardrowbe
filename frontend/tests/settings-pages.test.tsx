import { existsSync } from 'node:fs';
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import FitPage from '@/app/dashboard/fit-profile/page';
import MorePage from '@/app/dashboard/more/page';
import AccountPage from '@/app/dashboard/settings/account/page';
import ColorsPage from '@/app/dashboard/settings/colors/page';
import LookPage from '@/app/dashboard/settings/look/page';
import OldSettingsPage from '@/app/dashboard/settings/page';
import PreviewPhotoPage from '@/app/dashboard/settings/preview/page';
import SuggestionsPage from '@/app/dashboard/settings/suggestions/page';
import WashingPage from '@/app/dashboard/settings/washing/page';
import { forgetAutosaves } from '@/lib/hooks/use-autosave-fields';
import type { UserProfile } from '@/lib/hooks/use-user';
import { LOCATION_ADDRESS, PREVIEW_PHOTO_ADDRESS, settingsPlaces } from '@/lib/places';
import { PREFERENCE_PAGES } from '@/lib/settings-fields';
import type { Preferences } from '@/lib/types';
import { sourceFiles } from './source-files';

const state = vi.hoisted(() => ({
  preferences: {} as Partial<Preferences>,
  profile: undefined as Partial<UserProfile> | undefined,
  save: vi.fn(), profileSave: vi.fn(), reset: vi.fn(), replace: vi.fn(),
}));
vi.mock('next/navigation', () => ({ usePathname: () => '/', useRouter: () => state, useSearchParams: () => new URLSearchParams() }));
vi.mock('@/lib/hooks/use-preferences', () => ({
  usePreferences: () => ({ data: state.preferences, isLoading: false }),
  useUpdatePreferences: () => ({ mutateAsync: state.save }),
  useResetPreferences: () => ({ mutateAsync: state.reset }),
  useTestAIEndpoint: () => ({ mutateAsync: vi.fn() }),
}));
vi.mock('@/lib/hooks/use-user', () => ({
  useUserProfile: () => ({ data: state.profile, isLoading: false }),
  useUpdateUserProfile: () => ({ mutateAsync: state.profileSave }),
}));
vi.mock('@/lib/hooks/use-auth', () => ({ useAuth: () => ({ user: null }) }));
vi.mock('@/lib/hooks/use-sign-out', () => ({ useSignOut: () => vi.fn() }));
vi.mock('@/components/locale-switcher', () => ({ LocaleSwitcher: () => null }));
vi.mock('@/components/look-settings', () => ({ LookSettings: () => <p>look part</p> }));
vi.mock('@/components/access-token-settings', () => ({ AccessTokenSettings: () => <p>tokens part</p> }));
vi.mock('@/components/preview-photo-settings', () => ({ PreviewPhotoSettings: () => <p>preview part</p> }));
vi.mock('@/components/fit-profile-settings', () => ({ FitProfileSettings: () => <p>fit profile part</p> }));
vi.mock('@/components/outfit-regroup', () => ({
  OutfitCountingSettings: ({ onChange, onModeChange }: { onChange: (values: object) => void; onModeChange: (modes: object) => void }) => (
    <><button onClick={() => onChange({ socks: 2 })}>wash interval</button><button onClick={() => onModeChange({ socks: 'manual' })}>laundry mode</button></>
  ),
}));
vi.mock('@/components/ui/select', () => ({
  Select: ({ value, onValueChange, children }: { value: string; onValueChange: (value: string) => void; children: React.ReactNode }) => <select value={value} onChange={(event) => onValueChange(event.target.value)}>{children}</select>,
  SelectContent: ({ children }: { children: React.ReactNode }) => <>{children}</>,
  SelectItem: ({ value, children }: { value: string; children: React.ReactNode }) => <option value={value}>{children}</option>,
  SelectTrigger: () => null,
  SelectValue: () => null,
}));
vi.mock('sonner', () => ({ toast: { error: vi.fn(), success: vi.fn() } }));

const PAGES = { look: LookPage, colors: ColorsPage, fit: FitPage, washing: WashingPage, suggestions: SuggestionsPage, previewPhoto: PreviewPhotoPage, account: AccountPage };

beforeEach(() => {
  state.preferences = {
    standing_rules: ['Original'], color_favorites: ['navy'], color_avoid: [], color_season: null, temperature_unit: 'celsius',
    wash_interval_defaults: { socks: 1 }, ai_endpoints: [{ name: 'Home', url: 'http://home', vision_model: 'see', text_model: 'read', enabled: true }],
    preview_preferences: { lines: [], tuck: 'outfit', pose: 'surprise', rev: 'rev' },
  };
  state.profile = { id: 'me', display_name: 'Sam', location_name: 'London', location_lat: 1, location_lon: 2, timezone: 'UTC', body_measurements: { chest: 96 } };
  state.save.mockReset().mockImplementation(async (patch) => patch);
  state.profileSave.mockReset().mockImplementation(async (patch) => ({ ...state.profile, ...patch }));
  state.reset.mockReset().mockImplementation(async () => state.preferences);
  state.replace.mockReset();
  vi.stubGlobal('localStorage', { getItem: vi.fn(), setItem: vi.fn() });
});
afterEach(async () => {
  await act(async () => { cleanup(); });
  forgetAutosaves();
  window.history.replaceState(null, '', '/');
  vi.unstubAllGlobals();
});

const inputFor = (name: string) => screen.getByText(name).parentElement!.querySelector('input')!;
const type = (field: HTMLElement, value: string) => fireEvent.change(field, { target: { value } });

describe('the parts of the old page', () => {
  // One visible text for every part the single page had.
  const PARTS: [string, keyof typeof PAGES][] = [
    ['look part', 'look'],
    ['colors.colorsToAvoid', 'colors'], ['colorSeason.label', 'colors'],
    ['body.fields.height', 'fit'], ['body.unitSystem', 'fit'], ['body.sizeFields.shoeSize', 'fit'], ['fit profile part', 'fit'],
    ['wash interval', 'washing'], ['laundry mode', 'washing'],
    ['styles.casual', 'suggestions'], ['activeHours.start', 'suggestions'], ['temperature.unit', 'suggestions'],
    ['temperature.sensitivity', 'suggestions'], ['temperature.coldThreshold', 'suggestions'], ['temperature.hotThreshold', 'suggestions'],
    ['temperature.layering', 'suggestions'], ['standingRules.title', 'suggestions'], ['recommendations.defaultOccasion', 'suggestions'],
    ['recommendations.optionsPerDay', 'suggestions'], ['recommendations.varietyLevel', 'suggestions'], ['recommendations.avoidRepeatDays', 'suggestions'],
    ['recommendations.preferUnderused', 'suggestions'], ['recommendations.suggestUnderwear', 'suggestions'],
    ['preview part', 'previewPhoto'],
    ['account.name', 'account'], ['account.email', 'account'], ['location.cityLabel', 'account'], ['location.timezone', 'account'],
    ['location.useMyLocation', 'account'], ['tokens part', 'account'], ['aiEndpoints.addEndpoint', 'account'], ['reset', 'account'],
  ];

  it('are each on exactly one page', () => {
    const found = new Map(PARTS.map(([part]) => [part, [] as string[]]));
    for (const [name, Page] of Object.entries(PAGES)) {
      const view = render(<Page />);
      for (const [part, pages] of Array.from(found)) if (screen.queryAllByText(part).length) pages.push(name);
      view.unmount();
    }
    expect(Object.fromEntries(found)).toEqual(Object.fromEntries(PARTS.map(([part, page]) => [part, [page]])));
  });

  it('save each preference from exactly one page', () => {
    const fields = Object.values(PREFERENCE_PAGES).flat();
    expect(fields).toHaveLength(new Set(fields).size);
  });

  it('are on pages that exist, titled like their row and with a way back to More', () => {
    for (const [name, Page] of Object.entries(PAGES)) {
      const place = settingsPlaces().find((candidate) => candidate.id === name)!;
      expect(existsSync(`app${place.href}/page.tsx`), place.href).toBe(true);
      const view = render(<Page />);
      expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent(place.messageKey);
      expect(screen.getByRole('link', { name: 'backToMore' })).toHaveAttribute('href', '/dashboard/more#settings');
      view.unmount();
    }
  });
});

it('lists the places and then the settings on More', () => {
  render(<MorePage />);
  const names = (heading: string) => within(screen.getByRole('region', { name: heading })).getAllByRole('link').map((link) => link.textContent);
  expect(screen.getAllByRole('heading', { level: 2 }).map((heading) => heading.textContent)).toEqual(['places', 'settings']);
  expect(names('places')).toEqual(expect.arrayContaining(['suggestOutfit', 'outfits', 'trips', 'analytics']));
  expect(names('settings')).toEqual(['look', 'colors', 'fit', 'washing', 'suggestions', 'previewPhoto', 'account', 'notifications']);
  expect(names('places').filter((name) => names('settings').includes(name))).toEqual([]);
  expect(document.getElementById('settings')).toBe(screen.getByRole('region', { name: 'settings' }));
});

it.each([['#settings', 1], ['', 0]])('opens More at Settings only when the address names it (%s)', (hash, times) => {
  const scroll = vi.fn();
  Element.prototype.scrollIntoView = scroll;
  window.history.replaceState(null, '', `/dashboard/more${hash}`);
  render(<MorePage />);
  expect(scroll).toHaveBeenCalledTimes(times);
  if (times) expect(scroll.mock.instances[0]).toBe(document.getElementById('settings'));
});

describe('an old link', () => {
  it.each([
    ['', '/dashboard/more#settings'],
    ['#preview-photo', '/dashboard/settings/preview#preview-photo'],
    ['#fit-profile', '/dashboard/fit-profile#fit-profile'],
    ['#other', '/dashboard/more#settings'],
  ])('to /dashboard/settings%s leads to %s', (hash, target) => {
    window.history.replaceState(null, '', `/dashboard/settings${hash}`);
    render(<OldSettingsPage />);
    expect(state.replace).toHaveBeenCalledExactlyOnceWith(target);
  });

  it('is nowhere in the app: every settings address it names has a page', () => {
    const named = sourceFiles().flatMap(({ path: file, text }) =>
      Array.from(text.matchAll(/['"`](\/dashboard\/settings[^'"`]*)['"`]/g), (match) => ({ file, address: match[1] })));
    expect(named.map(({ address }) => address)).toEqual(expect.arrayContaining([PREVIEW_PHOTO_ADDRESS, LOCATION_ADDRESS]));
    for (const { file, address } of named) {
      const path = address.split('#')[0];
      expect(path, file).not.toBe('/dashboard/settings');
      expect(existsSync(`app${path}/page.tsx`), `${file}: ${address}`).toBe(true);
    }
  });

  it.each([[true, 1], [false, 0]])('to the location shows that part (named: %s)', (named, times) => {
    const scroll = vi.fn();
    Element.prototype.scrollIntoView = scroll;
    window.history.replaceState(null, '', named ? LOCATION_ADDRESS : '/dashboard/settings/account');
    render(<AccountPage />);
    expect(scroll).toHaveBeenCalledTimes(times);
    if (named) expect(scroll.mock.instances[0]).toBe(document.getElementById('location'));
  });
});

type Case = { edit: () => void; save: typeof state.save; patch: object; value: () => unknown };
const CASES: Record<string, Case> = {
  colors: { edit: () => fireEvent.change(screen.getByLabelText('colorSeason.label'), { target: { value: '' } }), save: state.save, patch: { color_season: null }, value: () => (screen.getByLabelText('colorSeason.label') as HTMLSelectElement).value },
  washing: { edit: () => fireEvent.click(screen.getByText('wash interval')), save: state.save, patch: { wash_intervals: { socks: 2 } }, value: () => null },
  suggestions: { edit: () => { const rules = screen.getByLabelText('standingRules.label'); type(rules, 'New'); fireEvent.blur(rules); }, save: state.save, patch: { standing_rules: ['New'] }, value: () => (screen.getByLabelText('standingRules.label') as HTMLTextAreaElement).value },
  fit: { edit: () => { const chest = inputFor('body.fields.chest'); type(chest, '100'); fireEvent.blur(chest); }, save: state.profileSave, patch: { body_measurements: { chest: 100 } }, value: () => inputFor('body.fields.chest').value },
  account: { edit: () => { const city = inputFor('location.cityLabel'); type(city, 'Paris'); fireEvent.blur(city); }, save: state.profileSave, patch: { location_name: 'Paris' }, value: () => inputFor('location.cityLabel').value },
};

describe.each(Object.entries(CASES))('the %s page', (name, { edit, save, patch, value }) => {
  const Page = PAGES[name as keyof typeof PAGES];
  beforeEach(() => { state.preferences.color_season = 'cool-winter'; });

  it('says Saving and then Saved', async () => {
    let finish!: (saved: object) => void;
    save.mockImplementationOnce(() => new Promise((resolve) => { finish = resolve; }));
    render(<Page />);
    edit();
    expect(screen.getByRole('status')).toHaveTextContent('autosave.saving');
    await act(async () => { finish(patch); });
    expect(save).toHaveBeenCalledExactlyOnceWith(patch);
    expect(screen.getByRole('status')).toHaveTextContent('autosave.saved');
  });

  it('says what failed to save and puts the old value back', async () => {
    save.mockRejectedValueOnce(new Error('offline'));
    render(<Page />);
    const before = value();
    edit();
    expect(await screen.findByRole('alert')).toHaveTextContent('autosave.error');
    expect(value()).toEqual(before);
  });
});

it.each([
  ['suggestions', () => type(screen.getByLabelText('standingRules.label'), 'Left here'), state.save, { standing_rules: ['Left here'] }],
  ['account', () => type(inputFor('location.latitude'), '3'), state.profileSave, { location_lat: 3, location_lon: 2 }],
  ['account', () => type(inputFor('aiEndpoints.fields.name'), 'Office'), state.save, { ai_endpoints: [expect.objectContaining({ name: 'Office' })] }],
  ['fit', () => type(inputFor('body.fields.chest'), '100'), state.profileSave, { body_measurements: { chest: 100 } }],
] as const)('sends a draft when the person leaves the %s page, and warns before the tab closes', async (name, edit, save, patch) => {
  const Page = PAGES[name];
  const view = render(<Page />);
  edit();
  const close = new Event('beforeunload', { cancelable: true });
  window.dispatchEvent(close);
  expect(close.defaultPrevented).toBe(true);
  view.unmount();
  await waitFor(() => expect(save).toHaveBeenCalledExactlyOnceWith(patch));
});

describe('two pages of one account', () => {
  it('send only their own fields, one after the other, and keep both values', async () => {
    let finish!: (saved: object) => void;
    state.save.mockImplementationOnce(() => new Promise((resolve) => { finish = resolve; }));
    render(<><ColorsPage /><SuggestionsPage /></>);
    fireEvent.change(screen.getByLabelText('colorSeason.label'), { target: { value: 'soft-summer' } });
    const unit = screen.getByText('temperature.unit').parentElement!.querySelector('select')!;
    fireEvent.change(unit, { target: { value: 'fahrenheit' } });
    await act(async () => { finish({ color_season: 'soft-summer', temperature_unit: 'celsius' }); });
    await waitFor(() => expect(state.save).toHaveBeenCalledTimes(2));
    expect(state.save.mock.calls.map(([patch]) => patch)).toEqual([{ color_season: 'soft-summer' }, { temperature_unit: 'fahrenheit' }]);
    expect(unit).toHaveValue('fahrenheit');
    expect(screen.getByLabelText('colorSeason.label')).toHaveValue('soft-summer');
  });

  it('in two tabs send only what each changed', async () => {
    const first = render(<FitPage />);
    const chest = inputFor('body.fields.chest');
    type(chest, '100');
    fireEvent.blur(chest);
    await screen.findByText('autosave.saved');
    first.unmount();
    // A second tab has its own memory and still holds the old profile.
    forgetAutosaves();
    render(<AccountPage />);
    const city = inputFor('location.cityLabel');
    type(city, 'Paris');
    fireEvent.blur(city);
    await waitFor(() => expect(state.profileSave).toHaveBeenLastCalledWith({ location_name: 'Paris' }));
    expect(state.profileSave.mock.calls[0][0]).toEqual({ body_measurements: { chest: 100 } });
  });

  it('report only their own failures', async () => {
    state.save.mockRejectedValueOnce(new Error('offline'));
    const first = render(<SuggestionsPage />);
    CASES.suggestions.edit();
    await screen.findByRole('alert');
    first.unmount();
    const second = render(<ColorsPage />);
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(screen.getByRole('status')).toHaveTextContent('autosave.saved');
    second.unmount();
    render(<SuggestionsPage />);
    expect(screen.getByRole('alert')).toHaveTextContent('autosave.error');
  });

  it('keep a failed Reset on Account until the person edits there', async () => {
    state.preferences.color_season = 'cool-winter';
    vi.stubGlobal('confirm', vi.fn(() => true));
    state.reset.mockRejectedValueOnce(new Error('offline'));
    const first = render(<AccountPage />);
    fireEvent.click(screen.getByRole('button', { name: 'reset' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('autosave.error');
    first.unmount();
    const second = render(<ColorsPage />);
    CASES.colors.edit();
    await waitFor(() => expect(state.save).toHaveBeenCalledOnce());
    expect(screen.getByRole('status')).toHaveTextContent('autosave.saved');
    second.unmount();
    render(<AccountPage />);
    expect(screen.getByRole('alert')).toHaveTextContent('autosave.error');
    fireEvent.click(screen.getByRole('switch'));
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('autosave.saved'));
  });

  it.each([
    ['suggestions', () => type(screen.getByLabelText('standingRules.label'), 'x'.repeat(301)), 'standingRules.limit'],
    ['account', () => type(inputFor('location.latitude'), '91'), 'location.errors.latitudeRange'],
    ['fit', () => type(inputFor('body.fields.chest'), '-1'), 'body.errors.positiveNumber'],
  ] as const)('say again what is wrong with a draft kept on the %s page', async (name, edit, message) => {
    const Page = PAGES[name];
    const first = render(<Page />);
    edit();
    first.unmount();
    render(<Page />);
    expect(screen.getByText(message)).toBeInTheDocument();
    expect(screen.getByText('autosave.error')).toBeInTheDocument();
    expect(screen.queryByText('autosave.saved')).not.toBeInTheDocument();
    expect(state.save).not.toHaveBeenCalled();
    expect(state.profileSave).not.toHaveBeenCalled();
  });

  it('keep invalid rules on their own page', async () => {
    const confirm = vi.fn(() => false);
    vi.stubGlobal('confirm', confirm);
    const first = render(<SuggestionsPage />);
    type(screen.getByLabelText('standingRules.label'), 'x'.repeat(301));
    first.unmount();
    const second = render(<ColorsPage />);
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('link', { name: 'backToMore' }));
    expect(confirm).not.toHaveBeenCalled();
    second.unmount();
    expect(state.save).not.toHaveBeenCalled();
    render(<SuggestionsPage />);
    expect(screen.getByLabelText('standingRules.label')).toHaveValue('x'.repeat(301));
  });
});

it('resets every page from Account once the person agrees', async () => {
  const confirm = vi.fn(() => false);
  vi.stubGlobal('confirm', confirm);
  state.reset.mockResolvedValue({ ...state.preferences, color_favorites: [], standing_rules: [] });
  render(<><AccountPage /><ColorsPage /><SuggestionsPage /></>);
  const reset = screen.getByRole('button', { name: 'reset' });
  expect(reset).toHaveAccessibleDescription('resetScope');
  expect(reset).toHaveClass('text-destructive');
  expect(reset).not.toHaveClass('text-highlight');
  fireEvent.click(reset);
  expect(confirm).toHaveBeenCalledWith('confirmReset');
  expect(state.reset).not.toHaveBeenCalled();
  confirm.mockReturnValue(true);
  fireEvent.click(reset);
  await waitFor(() => expect(screen.getByLabelText('standingRules.label')).toHaveValue(''));
  expect(state.reset).toHaveBeenCalledExactlyOnceWith('rev');
});
