import { LightboxProvider } from '@/lib/lightbox-context';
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
vi.mock('@/lib/hooks/use-history', () => ({
  useRateHistoryOutfit: () => ({ isPending: false }),
  useUndoHistoryWear: () => ({ isPending: false }),
}));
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

  it.each([[1, 1], [2, 2], [5, 2], [6, 2], [7, 3], [8, 3], [9, 3]])('keeps %i card pieces as square tiles at the top, %i across, beside the picture', (count, columns) => {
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

  it.each([[6, 'badge'], [7, 'dot']])('marks a piece in the wash on a %i-piece card beside a picture with a %s', (count, mark) => {
    const dirty = outfit(count, picture);
    dirty.items[0] = { ...dirty.items[0], needs_wash: true } as Outfit['items'][number];
    const { container } = render(<OutfitCard outfit={dirty} />);
    const tile = container.querySelector('.grid')!.children[0];
    const dot = tile.querySelector('[data-wash-mark="dot"]');
    if (mark === 'dot') {
      expect(dot).toHaveAttribute('aria-label', 'wash');
      expect(tile).not.toHaveTextContent('wash');
    } else {
      expect(dot).toBeNull();
      expect(tile).toHaveTextContent('wash');
    }
    expect(screen.getByText('piecesInWash')).toBeInTheDocument();
  });

  it('shows the word badge on a 7-piece card with no picture', () => {
    const dirty = outfit(7, null);
    dirty.items[0] = { ...dirty.items[0], needs_wash: true } as Outfit['items'][number];
    const { container } = render(<OutfitCard outfit={dirty} />);
    const tile = container.querySelector('.grid')!.children[0];
    expect(tile.querySelector('[data-wash-mark="dot"]')).toBeNull();
    expect(tile).toHaveTextContent('wash');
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

  function renderWear(photo: string | null) {
    return render(<OutfitHistoryCard
      outfit={{ id: 'look', name: 'Look', rating: null, wears: [] }}
      wear={{
        id: 'wear', local_date: '2026-12-15', note: null,
        items: [{ id: 'shirt', name: null, type: 'shirt', thumbnail_url: null }],
        photos: photo ? [{ urls: { medium_url: photo } }] : [],
      }}
    />, { wrapper: LightboxProvider });
  }

  it('puts the history picture beside the pieces and keeps the preview control below', () => {
    const { container } = renderWear(picture);
    const layout = container.querySelector('[data-layout="picture-beside"]')!;
    expect(layout.children[0]).toContainElement(screen.getAllByText('shirt')[0]);
    expect(layout.children[1]).toContainElement(screen.getByAltText('outfitPicture'));
    expect(layout).not.toContainElement(screen.getByRole('button', { name: 'show' }));
  });

  it('gives history pieces the full width with no picture', () => {
    const { container } = renderWear(null);
    expect(container.querySelector('[data-layout="picture-beside"]')).toBeNull();
    expect(screen.queryByAltText('outfitPicture')).not.toBeInTheDocument();
  });
});
