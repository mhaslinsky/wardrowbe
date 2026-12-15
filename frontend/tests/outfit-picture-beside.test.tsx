import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { OutfitPictureBeside } from '@/components/outfit-picture-beside';
import { OutfitCard } from '@/components/outfits/outfit-card';
import { OutfitHistoryCard } from '@/components/outfit-history-card';
import type { Outfit } from '@/lib/hooks/use-outfits';

vi.mock('@/lib/hooks/use-user', () => ({ useUserToday: () => () => '2026-12-15' }));
vi.mock('@/lib/hooks/use-outfit-title', () => ({ useOutfitTitle: () => () => 'Look' }));
vi.mock('@/lib/hooks/use-translated-constants', () => ({ useTypeLabel: () => (value: string) => value, useOccasionLabel: () => (value: string) => value }));
vi.mock('@/lib/hooks/use-outfits', () => ({ useRejectOutfit: () => ({ mutateAsync: vi.fn(), isPending: false }) }));
vi.mock('@/lib/hooks/use-outfit-preview', async () => {
  const { outfitPreviewNetworkFake } = await import('./outfit-preview-network-fake');
  return { useOutfitPreview: () => outfitPreviewNetworkFake };
});

const picture = '/photos/users/me/preview-photo/files/11111111-1111-4111-8111-111111111111/previews/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb_medium.jpg';
const outfit = (count: number, cardImageUrl: string | null) => ({
  id: 'look', name: 'Look', source: 'manual', occasion: 'casual', status: 'accepted',
  card_image_choice: 'photo', card_image_url: cardImageUrl,
  items: Array.from({ length: count }, (_, index) => ({ id: `piece-${index}`, type: 'shirt', name: `Piece ${index}` })),
}) as Outfit;

describe('outfit picture beside the pieces', () => {
  it('puts the pieces in the left column and the picture in the right one', () => {
    const { container } = render(<OutfitPictureBeside src={picture} alt="Look"><p>Pieces</p></OutfitPictureBeside>);
    const layout = container.querySelector('[data-layout="picture-beside"]')!;
    expect(layout).toHaveClass('grid-cols-2');
    expect(layout.children).toHaveLength(2);
    expect(layout.children[0]).toContainElement(screen.getByText('Pieces'));
    expect(layout.children[1]).toContainElement(screen.getByAltText('Look'));
    expect(screen.getByAltText('Look')).toHaveAttribute('src', picture);
  });

  it.each([null, undefined, ''])('gives the pieces the full width when the picture is %j', (source) => {
    const { container } = render(<OutfitPictureBeside src={source} alt="Look"><p>Pieces</p></OutfitPictureBeside>);
    expect(container.querySelector('[data-layout="picture-beside"]')).toBeNull();
    expect(container.firstElementChild).toBe(screen.getByText('Pieces'));
    expect(screen.queryByRole('img')).not.toBeInTheDocument();
  });

  it.each([[1, 1], [2, 2], [5, 2], [6, 2], [8, 3], [9, 3]])('keeps %i card pieces as square tiles at the top, %i across, beside the picture', (count, columns) => {
    const { container } = render(<OutfitCard outfit={outfit(count, picture)} />);
    const layout = container.querySelector('[data-layout="picture-beside"]')!;
    const grid = layout.querySelector<HTMLElement>('.grid')!;
    expect(grid.style.gridTemplateColumns).toBe(`repeat(${columns}, minmax(0, 1fr))`);
    expect(grid.style.gridTemplateRows).toBe('');
    expect(grid).toHaveClass('content-start');
    expect(grid.children).toHaveLength(Math.min(count, 8));
    for (const tile of Array.from(grid.children)) expect(tile).toHaveClass('aspect-square');
    expect(layout.lastElementChild).toContainElement(screen.getByAltText('Look'));
    expect(grid).not.toContainElement(screen.getByAltText('Look'));
  });

  it('keeps card pieces four across with no picture', () => {
    const { container } = render(<OutfitCard outfit={outfit(5, null)} />);
    expect(container.querySelector('[data-layout="picture-beside"]')).toBeNull();
    const grid = container.querySelector<HTMLElement>('.grid')!;
    expect(grid.style.gridTemplateColumns).toBe('repeat(4, minmax(0, 1fr))');
    expect(grid.style.gridTemplateRows).toBe('repeat(2, minmax(0, 1fr))');
    expect(grid.children[0]).not.toHaveClass('aspect-square');
    expect(screen.queryByAltText('Look')).not.toBeInTheDocument();
  });

  it('puts the history picture beside the pieces and keeps the preview control below', () => {
    const { container } = render(<OutfitHistoryCard outfit={outfit(2, picture)} onFeedback={vi.fn()} />);
    const layout = container.querySelector('[data-layout="picture-beside"]')!;
    expect(layout.children[0]).toContainElement(screen.getAllByText('shirt')[0]);
    expect(layout.children[1]).toContainElement(screen.getByAltText('outfitPicture'));
    expect(layout).not.toContainElement(screen.getByRole('button', { name: 'show' }));
  });

  it('gives history pieces the full width with no picture', () => {
    const { container } = render(<OutfitHistoryCard outfit={outfit(2, null)} onFeedback={vi.fn()} />);
    expect(container.querySelector('[data-layout="picture-beside"]')).toBeNull();
    expect(screen.queryByAltText('outfitPicture')).not.toBeInTheDocument();
  });
});
