import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { toast } from 'sonner';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import NotificationsPage from '@/app/dashboard/notifications/page';

const state = vi.hoisted(() => ({
  channels: {} as object, schedules: {} as object,
  update: vi.fn(), remove: vi.fn(), send: vi.fn(), updateSchedule: vi.fn(), removeSchedule: vi.fn(),
}));
vi.mock('@/lib/hooks/use-notifications', () => {
  const action = (mutateAsync: unknown = vi.fn()) => () => ({ mutateAsync, isPending: false });
  return {
    useNotificationSettings: () => state.channels,
    useSchedules: () => state.schedules,
    useCreateNotificationSetting: action(), useCreateSchedule: action(),
    useUpdateNotificationSetting: action(state.update), useDeleteNotificationSetting: action(state.remove),
    useTestNotificationSetting: action(state.send),
    useUpdateSchedule: action(state.updateSchedule), useDeleteSchedule: action(state.removeSchedule),
    useNtfyDefaults: () => ({ data: undefined }),
  };
});
vi.mock('@/lib/hooks/use-translated-constants', () => ({ useOccasionLabel: () => (value: string) => value, useOccasions: () => [] }));
vi.mock('@/lib/hooks/use-user', () => ({ useUserProfile: () => ({ data: undefined }) }));
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const channel = (id: string, name: string, enabled = true) => ({ id, channel: name, enabled, priority: 1, config: { topic: 'mine', address: 'me@example.com' }, config_error: null });
const schedule = (id: string, day: number, dayBefore = true) => ({ id, day_of_week: day, notification_time: '20:00', occasion: 'casual', enabled: true, notify: true, notify_day_before: dayBefore });

beforeEach(() => {
  vi.clearAllMocks();
  state.channels = { data: [channel('push', 'ntfy'), channel('mail', 'email', false)], isLoading: false };
  state.schedules = { data: [schedule('late', 6, false), schedule('early', 0)], isLoading: false };
  state.send.mockResolvedValue({ message: 'Sent' });
});

const answer = async (name: string) => fireEvent.click(within(await screen.findByRole('alertdialog')).getByRole('button', { name }));

describe('channels', () => {
  it('tests a channel that is on and not one that is off', async () => {
    render(<NotificationsPage />);
    expect(within(screen.getByRole('group', { name: 'channels.types.email' })).getByRole('button', { name: 'channels.test' })).toBeDisabled();
    fireEvent.click(within(screen.getByRole('group', { name: 'channels.types.ntfy' })).getByRole('button', { name: 'channels.test' }));
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith('Sent'));
    expect(state.send).toHaveBeenCalledWith('push');
  });

  it('turns a channel off, and deletes it only after a yes', async () => {
    render(<NotificationsPage />);
    fireEvent.click(screen.getByRole('switch', { name: 'channels.types.ntfy' }));
    expect(state.update).toHaveBeenCalledWith({ id: 'push', data: { enabled: false } });
    fireEvent.click(screen.getByRole('button', { name: 'delete: channels.types.ntfy' }));
    await answer('cancel');
    expect(state.remove).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'delete: channels.types.ntfy' }));
    await answer('delete');
    await waitFor(() => expect(state.remove).toHaveBeenCalledWith('push'));
  });
});

describe('schedules', () => {
  it('lists the week from Monday and says which evening a notification comes', () => {
    render(<NotificationsPage />);
    const [monday, sunday] = within(screen.getByRole('region', { name: 'schedule.title' })).getAllByRole('listitem');
    expect(monday).toHaveTextContent('days.monday');
    expect(monday).toHaveTextContent('schedule.notifyDayEvening');
    expect(sunday).toHaveTextContent('days.sunday');
    expect(sunday).not.toHaveTextContent('schedule.notifyDayEvening');
  });

  it('turns a schedule and its day before off, and deletes the right one', async () => {
    render(<NotificationsPage />);
    const [monday] = within(screen.getByRole('region', { name: 'schedule.title' })).getAllByRole('listitem');
    fireEvent.click(within(monday).getByRole('switch', { name: /^days.monday/ }));
    expect(state.updateSchedule).toHaveBeenLastCalledWith({ id: 'early', data: { enabled: false } });
    fireEvent.click(within(monday).getByRole('switch', { name: 'schedule.notifyDayBefore' }));
    expect(state.updateSchedule).toHaveBeenLastCalledWith({ id: 'early', data: { notify_day_before: false } });
    fireEvent.click(within(monday).getByRole('button', { name: /^delete/ }));
    await answer('delete');
    await waitFor(() => expect(state.removeSchedule).toHaveBeenCalledWith('early'));
  });
});

it('tells loading, failed and empty apart, and always offers to add', () => {
  state.channels = { data: undefined, isLoading: true };
  state.schedules = { data: undefined, isLoading: false, isError: true };
  const { rerender } = render(<NotificationsPage />);
  expect(screen.getByRole('status')).toHaveTextContent('loading');
  expect(screen.getByRole('alert')).toHaveTextContent('somethingWentWrong');
  expect(screen.queryByText('schedule.noSchedules')).not.toBeInTheDocument();
  state.channels = { data: [], isLoading: false };
  state.schedules = { data: [], isLoading: false };
  rerender(<NotificationsPage />);
  expect(screen.getByText('channels.noChannels')).toBeInTheDocument();
  expect(screen.getByText('schedule.noSchedules')).toBeInTheDocument();
  expect(screen.getByRole('button', { name: 'channels.addChannel' })).toBeInTheDocument();
  expect(screen.getByRole('button', { name: 'schedule.addSchedule' })).toBeInTheDocument();
  expect(screen.getByRole('link', { name: 'backToMore' })).toHaveAttribute('href', '/dashboard/more#settings');
});
