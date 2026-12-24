import { fireEvent, render, screen, within } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { WashingSettings } from '@/components/washing-settings';

const state = vi.hoisted(() => ({ types: [{ type: 'socks', count: 2 }] }));
vi.mock('@/lib/hooks/use-items', () => ({
  useItemTypes: () => ({ data: state.types, isLoading: false, isError: false }),
}));
vi.mock('@/lib/hooks/use-translated-constants', () => ({
  useTypeLabel: () => (type: string) => type === 'socks' ? 'Socks' : 'Shirt',
}));
const change = vi.fn();
const changeMode = vi.fn();
const changeIdentity = vi.fn();
const defaults = { socks: 1, shirt: 3, hat: 1 };
const modeProps = {
  modes: {}, onModeChange: changeMode, identityTypes: {}, onIdentityTypeChange: changeIdentity,
};

beforeEach(() => {
  change.mockClear();
  changeMode.mockClear();
  changeIdentity.mockClear();
  state.types = [{ type: 'socks', count: 2 }];
});

it('shows only owned types and their current setting', () => {
  render(<WashingSettings {...modeProps} values={{ socks: 2 }} defaults={defaults} onChange={change} />);
  expect(screen.getByRole('combobox', { name: 'Socks' })).toHaveValue('2');
  expect(screen.queryByRole('combobox', { name: 'Shirt' })).not.toBeInTheDocument();
});

it('offers 1 to 30 wears and Never', () => {
  render(<WashingSettings {...modeProps} values={{}} defaults={defaults} onChange={change} />);
  const select = screen.getByRole('combobox', { name: 'Socks' });
  expect(select).toHaveValue('1');
  expect(within(select).getAllByRole('option')).toHaveLength(31);
  fireEvent.change(select, { target: { value: '999' } });
  expect(change).toHaveBeenCalledWith({ socks: 999 });
});

it('resets a type without removing another type setting', () => {
  render(<WashingSettings {...modeProps} values={{ socks: 2, shirt: 5 }} defaults={defaults} onChange={change} />);
  fireEvent.click(screen.getByRole('button', { name: 'washing.reset' }));
  expect(change).toHaveBeenCalledWith({ shirt: 5 });
});

it('offers Reset only for a type whose interval was changed', () => {
  state.types = [{ type: 'socks', count: 2 }, { type: 'shirt', count: 1 }];
  render(<WashingSettings {...modeProps} values={{ shirt: 5 }} defaults={defaults} onChange={change} />);
  fireEvent.click(screen.getByRole('button', { name: 'washing.reset' }));
  expect(change).toHaveBeenCalledWith({});
});

it('explains once why some switches cannot be changed', () => {
  state.types = [{ type: 'socks', count: 2 }, { type: 'shirt', count: 1 }, { type: 'jeans', count: 1 }];
  render(<WashingSettings {...modeProps} values={{}} defaults={{ ...defaults, jeans: 5 }} onChange={change} />);
  const [socks, shirt, jeans] = screen.getAllByRole('switch');
  expect(screen.getAllByText('counting.fixed')).toHaveLength(1);
  expect(shirt).toHaveAccessibleDescription('counting.fixed');
  expect(jeans).toHaveAccessibleDescription('counting.fixed');
  expect(socks).not.toHaveAccessibleDescription();
});

it('grays out only the switches that always count, not those locked for a moment', () => {
  state.types = [{ type: 'socks', count: 2 }, { type: 'shirt', count: 1 }];
  render(<WashingSettings {...modeProps} switchesLocked values={{}} defaults={defaults} onChange={change} />);
  const [socks, shirt] = screen.getAllByRole('switch');
  expect(socks).toBeDisabled();
  expect(shirt).toBeDisabled();
  expect(socks).toHaveClass('disabled:opacity-100');
  expect(socks).not.toHaveClass('disabled:opacity-50');
  expect(shirt).toHaveClass('disabled:opacity-50');
});

it('moves focus to the first control of the row when its Reset disappears', () => {
  state.types = [{ type: 'shirt', count: 1 }, { type: 'socks', count: 2 }];
  const view = render(<WashingSettings {...modeProps} values={{ socks: 2 }} defaults={defaults} onChange={change} />);
  const reset = screen.getByRole('button', { name: 'washing.reset' });
  reset.focus();
  fireEvent.click(reset);
  view.rerender(<WashingSettings {...modeProps} values={{}} defaults={defaults} onChange={change} />);
  expect(screen.queryByRole('button', { name: 'washing.reset' })).not.toBeInTheDocument();
  expect(screen.getAllByRole('combobox', { name: 'washing.laundryMode' })[1]).toHaveFocus();
});

it('defaults to Count wears and preserves other types when changing a mode', () => {
  render(<WashingSettings {...modeProps} modes={{ shirt: 'manual' }} values={{}} defaults={defaults} onChange={change} />);
  const mode = screen.getByRole('combobox', { name: 'washing.laundryMode' });
  expect(mode).toHaveValue('count');
  fireEvent.change(mode, { target: { value: 'manual' } });
  expect(changeMode).toHaveBeenCalledWith({ socks: 'manual', shirt: 'manual' });
  expect(change).not.toHaveBeenCalled();
});

it('disables interval controls for manual types and allows switching back', () => {
  render(<WashingSettings {...modeProps} modes={{ socks: 'manual' }} values={{ socks: 2 }} defaults={defaults} onChange={change} />);
  const mode = screen.getByRole('combobox', { name: 'washing.laundryMode' });
  expect(mode).toHaveValue('manual');
  expect(screen.getByRole('combobox', { name: 'Socks' })).toBeDisabled();
  expect(screen.getByRole('button', { name: 'washing.reset' })).toBeDisabled();
  fireEvent.change(mode, { target: { value: 'count' } });
  expect(changeMode).toHaveBeenCalledWith({ socks: 'count' });
});

it.each([{ types: [] }, { types: [{ type: 'unknown', count: 1 }] }])('shows an empty state without supported owned types: %j', ({ types }) => {
  state.types = types;
  render(<WashingSettings {...modeProps} values={{}} defaults={defaults} onChange={change} />);
  expect(screen.getByText('washing.empty')).toBeInTheDocument();
  expect(screen.queryByRole('combobox')).not.toBeInTheDocument();
});

it('shows role defaults and saves an override without changing laundry settings', () => {
  state.types = [{ type: 'socks', count: 2 }, { type: 'hat', count: 1 }];
  render(<WashingSettings {...modeProps} values={{}} defaults={defaults} onChange={change} />);
  const [socks, hat] = screen.getAllByRole('switch', { name: 'washing.countsTowardOutfitForType' });
  expect(socks).not.toBeChecked();
  expect(hat).not.toBeChecked();
  fireEvent.click(socks);
  expect(changeIdentity).toHaveBeenCalledWith({ socks: true });
  expect(change).not.toHaveBeenCalled();
  expect(changeMode).not.toHaveBeenCalled();
});

it('honors explicit false and preserves other types when toggling', () => {
  state.types = [{ type: 'socks', count: 2 }, { type: 'hat', count: 1 }];
  render(<WashingSettings {...modeProps} identityTypes={{ socks: true, hat: false }} values={{}} defaults={defaults} onChange={change} />);
  const [socks, hat] = screen.getAllByRole('switch', { name: 'washing.countsTowardOutfitForType' });
  expect(socks).toBeChecked();
  expect(hat).not.toBeChecked();
  fireEvent.click(socks);
  expect(changeIdentity).toHaveBeenCalledWith({ socks: false, hat: false });
});
