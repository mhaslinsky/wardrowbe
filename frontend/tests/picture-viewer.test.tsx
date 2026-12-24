import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClientProvider } from '@tanstack/react-query';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { ReactNode } from 'react';

import { ImageLightbox } from '@/components/image-lightbox';
import { ItemPhotoViewer } from '@/components/item-photo-viewer';
import { OutfitPicture } from '@/components/look/outfit/picture';
import { OutfitPhoto } from '@/components/outfit-photo';
import { OutfitPreview } from '@/components/outfit-preview';
import { OutfitRecordSections } from '@/components/outfit-record-sections';
import { PreviewPhotoSettings } from '@/components/preview-photo-settings';
import { Dialog, DialogContent, DialogTitle } from '@/components/ui/dialog';
import type { OutfitRecordDetail } from '@/lib/hooks/use-outfit-record';
import { LightboxProvider, useLightbox } from '@/lib/lightbox-context';
import { createQueryClient } from '@/lib/query-client';
import type { Outfit } from '@/lib/types';

vi.mock('next/link', () => ({
  default: ({ href, replace, onClick, children, ...rest }: React.ComponentProps<'a'> & { replace?: boolean }) => (
    <a href={href} data-replace={String(Boolean(replace))} {...rest} onClick={(event) => { onClick?.(event); event.preventDefault(); }}>{children}</a>
  ),
}));
vi.mock('@/lib/hooks/use-outfit-preview', () => ({
  previewAngles: ['front'],
  useOutfitPreview: () => ({ preview: { image_url: '/ai.jpg', medium_url: '/ai-small.jpg', created_at: '2026-12-01T00:00:00Z', stale: false, comment: '' }, pending: false }),
  usePreviewPhoto: () => ({ photos: { front: { image_url: '/front.jpg', medium_url: '/front-small.jpg' } }, loading: false, pending: false, error: false, save: vi.fn() }),
}));
vi.mock('@/lib/hooks/use-preferences', () => ({
  usePreferences: () => ({ data: undefined }),
  useUpdatePreferences: () => ({ isPending: false, mutateAsync: vi.fn() }),
}));

const PAGE = { page: 'outfit' };

function Viewer({ children }: { children: ReactNode }) {
  return (
    <QueryClientProvider client={createQueryClient()}>
      <LightboxProvider>
        {children}
        <ImageLightbox />
      </LightboxProvider>
    </QueryClientProvider>
  );
}

function Page() {
  const { open } = useLightbox();
  return (
    <>
      <input aria-label="note" />
      <button type="button" onClick={() => open([{ uri: '/full.jpg', itemId: 'shirt', itemName: 'Shirt' }], 0)}>show</button>
    </>
  );
}

const viewer = () => screen.queryByRole('dialog', { name: 'lightbox' });
const closed = () => waitFor(() => expect(viewer()).toBeNull());
const show = () => fireEvent.click(screen.getByText('show'));
const container = () => document.querySelector('.yarl__container')!;

function popped(count = 1) {
  return new Promise<void>((resolve) => {
    let seen = 0;
    const heard = () => {
      seen += 1;
      if (seen < count) return;
      window.removeEventListener('popstate', heard);
      resolve();
    };
    window.addEventListener('popstate', heard);
  });
}

async function openViewer() {
  show();
  await waitFor(() => expect(container()).toBeTruthy());
}

const closers = {
  button: () => fireEvent.click(screen.getByRole('button', { name: 'close' })),
  escape: () => fireEvent.keyDown(container(), { key: 'Escape', code: 'Escape' }),
  backdrop: () => {
    const slide = document.querySelector('.yarl__slide_current')!;
    fireEvent.pointerDown(slide, { pointerId: 1, clientX: 0, clientY: 0 });
    fireEvent.pointerUp(slide, { pointerId: 1, clientX: 0, clientY: 0 });
  },
};

beforeEach(() => {
  window.history.replaceState(null, '', '/dashboard');
  window.history.pushState(PAGE, '', '/dashboard/outfits/look');
});
afterEach(async () => {
  vi.restoreAllMocks();
  const real = window.history.back.bind(window.history);
  let removed: Promise<void> | undefined;
  vi.spyOn(window.history, 'back').mockImplementation(() => { removed = popped(); real(); });
  cleanup();
  await removed;
  vi.restoreAllMocks();
});

describe('back closes the viewer', () => {
  it('adds one entry, and back closes the viewer on the same page', async () => {
    render(<Viewer><Page /></Viewer>);
    fireEvent.change(screen.getByLabelText('note'), { target: { value: 'unsaved' } });
    const length = window.history.length;
    await openViewer();
    expect(window.history.length).toBe(length + 1);

    const back = popped();
    window.history.back();
    await back;

    await closed();
    expect(window.history.state).toEqual(PAGE);
    expect(window.location.pathname).toBe('/dashboard/outfits/look');
    expect(screen.getByLabelText('note')).toHaveValue('unsaved');
  });

  it.each(Object.keys(closers) as (keyof typeof closers)[])('closing by %s removes its entry', async (method) => {
    render(<Viewer><Page /></Viewer>);
    await openViewer();
    const went = vi.spyOn(window.history, 'back');
    const back = popped();
    closers[method]();
    await back;

    await closed();
    expect(window.history.state).toEqual(PAGE);
    expect(went).toHaveBeenCalledTimes(1);
  });

  it('leaves no entries behind after repeated use', async () => {
    render(<Viewer><Page /></Viewer>);
    const length = window.history.length;
    for (const _round of [1, 2, 3]) {
      await openViewer();
      const back = popped();
      closers.button();
      await back;
      await closed();
    }
    expect(window.history.length).toBe(length + 1);
    expect(window.history.state).toEqual(PAGE);
  });

  it('adds one entry for a double tap', async () => {
    render(<Viewer><Page /></Viewer>);
    const length = window.history.length;
    show();
    await openViewer();
    expect(window.history.length).toBe(length + 1);
    const back = popped();
    window.history.back();
    await back;
    expect(window.history.state).toEqual(PAGE);
  });

  it('keeps one entry when reopened before the close has left the old one', async () => {
    render(<Viewer><Page /></Viewer>);
    const length = window.history.length;
    await openViewer();
    const real = window.history.back.bind(window.history);
    const held = vi.spyOn(window.history, 'back').mockImplementation(() => {});
    closers.button();
    await waitFor(() => expect(held).toHaveBeenCalledTimes(1));
    await closed();
    await openViewer();

    const back = popped();
    real();
    await back;

    await waitFor(() => expect(window.history.state).not.toEqual(PAGE));
    expect(window.history.length).toBe(length + 1);
    expect(viewer()).not.toBeNull();
  });

  it('steps back over its old entry after forward', async () => {
    render(<Viewer><Page /></Viewer>);
    await openViewer();
    const back = popped();
    window.history.back();
    await back;
    await closed();

    const there = popped(2);
    window.history.forward();
    await there;

    expect(window.history.state).toEqual(PAGE);
    expect(viewer()).toBeNull();
  });

  it('steps back over an entry left by a reload', async () => {
    window.history.pushState({ ...PAGE, photoViewer: true }, '');
    const back = popped();
    render(<Viewer><Page /></Viewer>);
    await back;
    expect(window.history.state).toEqual(PAGE);
  });

  it('still removes its entry after the router rewrites the history state', async () => {
    render(<Viewer><Page /></Viewer>);
    await openViewer();
    window.history.replaceState({ refreshed: true }, '');
    const back = popped();
    closers.button();
    await back;
    expect(window.history.state).toEqual(PAGE);
  });

  it('gives its entry to a page that arrives while it is open', async () => {
    render(<Viewer><Page /></Viewer>);
    const length = window.history.length;
    await openViewer();
    const went = vi.spyOn(window.history, 'back');

    act(() => window.history.pushState({ ...window.history.state }, '', '/dashboard/outfits/new'));

    await closed();
    expect(window.history.length).toBe(length + 1);
    expect(window.history.state?.photoViewer).toBeUndefined();
    expect(went).not.toHaveBeenCalled();
    const back = popped();
    window.history.go(-1);
    await back;
    expect(window.history.state).toEqual(PAGE);
    const there = popped();
    window.history.forward();
    await there;
    expect(window.location.pathname).toBe('/dashboard/outfits/new');
    expect(went).not.toHaveBeenCalled();
  });

  it.each([
    ['with no address', undefined],
    ['with the same address', '/dashboard/outfits/look'],
  ])('keeps its mark when the router rewrites the entry %s', async (_name, url) => {
    render(<Viewer><Page /></Viewer>);
    await openViewer();
    window.history.replaceState({ refreshed: true }, '', url);
    expect(window.history.state.photoViewer).toBeTruthy();
    expect(viewer()).not.toBeNull();

    const back = popped();
    window.history.go(-1);
    await back;
    await closed();
    // The entry left ahead is still known as the viewer's, so it is stepped back over.
    const there = popped(2);
    window.history.forward();
    await there;
    expect(window.history.state).toEqual(PAGE);
  });

  it('puts scroll restoration back after a reload on a #part address', async () => {
    window.history.pushState(PAGE, '', '/dashboard/settings#preview-photo');
    window.history.pushState({ ...PAGE, photoViewer: 'auto' }, '');
    window.history.scrollRestoration = 'manual';
    const back = popped();
    render(<Viewer><Page /></Viewer>);
    await back;
    await waitFor(() => expect(window.history.scrollRestoration).toBe('auto'));
  });

  it('puts scroll restoration back when the address moves on under it', async () => {
    window.history.pushState(PAGE, '', '/dashboard/settings#preview-photo');
    window.history.scrollRestoration = 'auto';
    render(<Viewer><Page /></Viewer>);
    await openViewer();

    act(() => window.history.replaceState({ ...window.history.state }, '', '/dashboard/wardrobe'));
    expect(window.history.state?.photoViewer).toBeUndefined();

    await closed();
    await waitFor(() => expect(window.history.scrollRestoration).toBe('auto'));
    // The mode belongs to each entry, and the one underneath still holds it.
    window.history.scrollRestoration = 'manual';
    const back = popped();
    window.history.go(-1);
    await back;
    await waitFor(() => expect(window.history.scrollRestoration).toBe('auto'));
  });

  // Chrome jumps to the #part on the way back and loses the place, so it must not restore here.
  it.each(Object.keys(closers) as (keyof typeof closers)[])('keeps the browser from scrolling a #part address when closed by %s', async (method) => {
    window.history.pushState(PAGE, '', '/dashboard/settings#preview-photo');
    window.history.scrollRestoration = 'auto';
    render(<Viewer><Page /></Viewer>);
    await openViewer();
    expect(window.history.scrollRestoration).toBe('manual');
    const back = popped();
    closers[method]();
    await back;
    await waitFor(() => expect(window.history.scrollRestoration).toBe('auto'));
  });

  it('leaves scrolling to the browser on an address without a #part', async () => {
    window.history.scrollRestoration = 'auto';
    render(<Viewer><Page /></Viewer>);
    await openViewer();
    expect(window.history.scrollRestoration).toBe('auto');
  });

  it('replaces its entry when the wardrobe link is followed', async () => {
    render(<Viewer><Page /></Viewer>);
    await openViewer();
    const went = vi.spyOn(window.history, 'back');
    const link = screen.getByRole('link', { name: 'openInWardrobe' });
    expect(link).toHaveAttribute('href', '/dashboard/wardrobe?item=shirt');
    expect(link).toHaveAttribute('data-replace', 'true');
    fireEvent.click(link);
    await closed();
    expect(went).not.toHaveBeenCalled();
  });

  it('stays open when the wardrobe link opens a new tab', async () => {
    render(<Viewer><Page /></Viewer>);
    await openViewer();
    const went = vi.spyOn(window.history, 'back');
    fireEvent.click(screen.getByRole('link', { name: 'openInWardrobe' }), { ctrlKey: true });
    expect(viewer()).not.toBeNull();
    expect(went).not.toHaveBeenCalled();
  });
});

describe('opened from inside a dialog', () => {
  it.each(Object.keys(closers) as (keyof typeof closers)[])('closing by %s leaves the dialog open', async (method) => {
    render(
      <Viewer>
        <Dialog open>
          <DialogContent aria-describedby={undefined}>
            <DialogTitle>preview</DialogTitle>
            <Page />
          </DialogContent>
        </Dialog>
      </Viewer>,
    );
    screen.getByText('show').focus();
    await openViewer();
    expect(viewer()!.contains(container())).toBe(true);
    const back = popped();
    closers[method]();
    await back;

    await closed();
    expect(screen.getByRole('dialog', { name: 'preview' })).toBeInTheDocument();
    await waitFor(() => expect(screen.getByText('show')).toHaveFocus());
  });
});

const outfit = { id: 'look', selfie_photo: { image_url: '/me.jpg', medium_url: '/me-small.jpg' }, card_image_choice: 'automatic' } as unknown as Outfit;
const record = {
  id: 'look', notes: null, rating: null, ride_along_item_ids: [], pieces: [], suggested_dates: [], similar: [],
  photos: [{ id: 'photo', urls: { image_url: '/record.jpg', medium_url: '/record-small.jpg' } }],
  wears: [],
} as OutfitRecordDetail;

const pictures: [string, ReactNode, string][] = [
  ['the outfit page picture', <OutfitPicture key="page" drawn src="/small.jpg" full="/large.jpg" alt="AI preview">pieces</OutfitPicture>, '/large.jpg'],
  ['the photo of me', <OutfitPhoto key="photo" outfit={outfit} />, '/me.jpg'],
  ['the AI preview', <OutfitPreview key="preview" outfitId="look" cardImageIsPreview={false} />, '/ai.jpg'],
  ['an earlier photo', <OutfitRecordSections key="record" record={record} outfitId="look" />, '/record.jpg'],
  ['a reference photo', <PreviewPhotoSettings key="reference" />, '/front.jpg'],
];

describe('pictures open in the viewer', () => {
  it.each(pictures)('opens %s at full size', async (_name, element, full) => {
    render(<Viewer>{element}</Viewer>);
    const show = screen.queryByRole('button', { name: 'showPhotos' });
    if (show) fireEvent.click(show);
    const button = screen.getByRole('button', { name: 'open' });
    expect(document.querySelector(`a[href="${full}"]`)).toBeNull();

    fireEvent.click(button);
    await waitFor(() => expect(document.querySelector('.yarl__slide_current img')).toHaveAttribute('src', full));
    expect(screen.queryByRole('button', { name: 'next' })).toBeNull();
  });
});

describe('item photo viewer', () => {
  const item = (
    <ItemPhotoViewer images={[{ id: 'primary', url: '/item.jpg' }]} index={0} alt="Shirt">
      <span>Photo</span>
    </ItemPhotoViewer>
  );
  // As on the item dialog, with the app's own viewer mounted and idle beside it.
  const dialog = (shown: boolean) => (
    <Viewer>
      <Dialog open={shown}>
        <DialogContent aria-describedby={undefined}>
          <DialogTitle>item</DialogTitle>
          {item}
        </DialogContent>
      </Dialog>
    </Viewer>
  );
  const photo = () => screen.queryByRole('dialog', { name: 'Shirt' });
  const gone = () => waitFor(() => expect(photo()).toBeNull());
  async function openPhoto() {
    fireEvent.click(screen.getByRole('button', { name: 'open' }));
    await waitFor(() => expect(container()).toBeTruthy());
  }
  const ways = {
    button: () => fireEvent.click(screen.getByRole('button', { name: 'close' })),
    escape: closers.escape,
    backdrop: closers.backdrop,
  };

  it('adds one entry, and back closes the photo with the item dialog still open', async () => {
    render(dialog(true));
    const length = window.history.length;
    await openPhoto();
    expect(window.history.length).toBe(length + 1);
    const went = vi.spyOn(window.history, 'back');

    const back = popped();
    window.history.go(-1);
    await back;

    await gone();
    expect(screen.getByRole('dialog', { name: 'item' })).toBeInTheDocument();
    expect(window.history.state).toEqual(PAGE);
    expect(went).not.toHaveBeenCalled();
  });

  it.each(Object.keys(ways) as (keyof typeof ways)[])('closing by %s removes its entry', async (method) => {
    render(dialog(true));
    await openPhoto();
    const went = vi.spyOn(window.history, 'back');
    const back = popped();
    ways[method]();
    await back;
    await gone();
    expect(screen.getByRole('dialog', { name: 'item' })).toBeInTheDocument();
    expect(window.history.state).toEqual(PAGE);
    expect(went).toHaveBeenCalledTimes(1);
  });

  it('removes its entry when the item dialog closes with the photo open', async () => {
    const view = render(dialog(true));
    await openPhoto();
    const went = vi.spyOn(window.history, 'back');
    const back = popped();
    view.rerender(dialog(false));
    await back;
    expect(photo()).toBeNull();
    expect(window.history.state).toEqual(PAGE);
    expect(went).toHaveBeenCalledTimes(1);
  });

  it('keeps one entry when reopened before the close has left the old one', async () => {
    render(dialog(true));
    const length = window.history.length;
    await openPhoto();
    const real = window.history.back.bind(window.history);
    const held = vi.spyOn(window.history, 'back').mockImplementation(() => {});
    ways.button();
    await waitFor(() => expect(held).toHaveBeenCalledTimes(1));
    await gone();
    await openPhoto();

    const back = popped();
    real();
    await back;

    await waitFor(() => expect(window.history.state).not.toEqual(PAGE));
    expect(window.history.length).toBe(length + 1);
    expect(photo()).not.toBeNull();
  });

  it('steps back once over its old entry after forward, with two views listening', async () => {
    render(dialog(true));
    await openPhoto();
    const back = popped();
    window.history.go(-1);
    await back;
    await gone();
    const went = vi.spyOn(window.history, 'back');

    const there = popped(2);
    window.history.forward();
    await there;

    expect(went).toHaveBeenCalledTimes(1);
    expect(window.history.state).toEqual(PAGE);
  });

  it('steps back once over an entry left by a reload, with two views mounting', async () => {
    window.history.pushState({ ...PAGE, photoViewer: true }, '');
    const went = vi.spyOn(window.history, 'back');
    const back = popped();
    render(dialog(true));
    await back;
    expect(went).toHaveBeenCalledTimes(1);
    expect(window.history.state).toEqual(PAGE);
  });
});
