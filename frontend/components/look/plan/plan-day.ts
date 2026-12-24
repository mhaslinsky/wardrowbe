import { shiftDay } from '@/components/look/week-strip';

// The server's own limits: how far ahead it takes a plan, and how far ahead it makes options.
export const PLAN_DAYS = 366;
export const OPTION_DAYS = 7;

export const planPath = (day: string) => `/dashboard/plan?date=${day}`;

/** Whether the page before this one is that day's plan. Browsers without the Navigation API say no. */
export function cameFromPlan(day: string): boolean {
  const { navigation } = window as { navigation?: { entries(): { url: string | null }[]; currentEntry: { index: number } | null } };
  const url = navigation?.entries()[(navigation.currentEntry?.index ?? 0) - 1]?.url;
  return !!url?.endsWith(planPath(day));
}

export function isDay(value: string | null): value is string {
  if (!value || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return false;
  const noon = new Date(`${value}T12:00:00Z`);
  // A day such as February 30 either fails to parse or rolls over into March.
  return !Number.isNaN(noon.getTime()) && noon.toISOString().slice(0, 10) === value;
}

/** The day, if it is a real date from tomorrow to the last one that can be planned. */
export function planDay(value: string | null, today: string): string | null {
  return isDay(value) && value > today && value <= shiftDay(today, PLAN_DAYS) ? value : null;
}
