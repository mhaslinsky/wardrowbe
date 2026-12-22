import type { Outfit } from '@/lib/hooks/use-outfits';

export interface LabelWords {
  occasion: (occasion: string) => string;
  type: (type: string) => string;
  list: (names: string[]) => string;
  withPieces: (name: string, pieces: string) => string;
  numbered: (label: string, number: number) => string;
}

/** One label per Replace choice, no two alike. */
export function replacementLabels(choices: Outfit[], wornOutfitId: string, words: LabelWords): string[] {
  const names = choices.map((choice) => choice.name || words.occasion(choice.occasion));
  const labels = choices.map((choice, index) => {
    // A variant of the worn outfit, or a shared name, is told apart by its pieces.
    const shared = names.some((name, other) => other !== index && name === names[index]);
    if ((!shared && choice.id !== wornOutfitId) || !choice.items.length) return names[index];
    return words.withPieces(names[index], words.list(choice.items.map((item) => item.name || words.type(item.type))));
  });
  return labels.map((label, index) =>
    labels.indexOf(label) === labels.lastIndexOf(label)
      ? label
      : words.numbered(label, labels.slice(0, index + 1).filter((other) => other === label).length));
}
