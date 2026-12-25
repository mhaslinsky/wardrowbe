const ON_DEMAND_ORIGINS = ['on_demand', 'manual', 'external', 'inspiration'];

export interface DayIndicators {
  scheduled: boolean;
  onDemand: boolean;
  worn: boolean;
}

export function buildCalendarIndicators(
  suggestions: { suggested_for: string; origin?: string }[],
  wornDates: string[],
): Map<string, DayIndicators> {
  const map = new Map<string, DayIndicators>();
  const day = (date: string) => {
    const entry = map.get(date) ?? { scheduled: false, onDemand: false, worn: false };
    map.set(date, entry);
    return entry;
  };
  for (const suggestion of suggestions) {
    const entry = day(suggestion.suggested_for);
    // An origin this page does not know still marks the day, with the first dot.
    if (ON_DEMAND_ORIGINS.includes(suggestion.origin ?? '')) entry.onDemand = true;
    else entry.scheduled = true;
  }
  for (const date of wornDates) day(date).worn = true;
  return map;
}
