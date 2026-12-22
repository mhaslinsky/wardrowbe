const ON_DEMAND_ORIGINS = ['on_demand', 'manual', 'external', 'inspiration'];

/** A pairing's suggestion belongs to its source item, not to a day. */
export function isPairingSuggestion(suggestion: { occasion: string | null; origin?: string }) {
  return suggestion.occasion === 'pairing' || suggestion.origin === 'pairing';
}

export interface DayIndicators {
  scheduled: boolean;
  onDemand: boolean;
  worn: boolean;
}

// Pairings are anchored to a source item, not to a day, so a suggested one marks no day; a worn
// one does.
export function buildCalendarIndicators(
  suggestions: { suggested_for: string; occasion: string | null; origin?: string }[],
  wornDates: string[],
): Map<string, DayIndicators> {
  const map = new Map<string, DayIndicators>();
  const day = (date: string) => {
    const entry = map.get(date) ?? { scheduled: false, onDemand: false, worn: false };
    map.set(date, entry);
    return entry;
  };
  for (const suggestion of suggestions) {
    if (isPairingSuggestion(suggestion)) continue;
    const entry = day(suggestion.suggested_for);
    // An origin this page does not know still marks the day, with the first dot.
    if (ON_DEMAND_ORIGINS.includes(suggestion.origin ?? '')) entry.onDemand = true;
    else entry.scheduled = true;
  }
  for (const date of wornDates) day(date).worn = true;
  return map;
}
