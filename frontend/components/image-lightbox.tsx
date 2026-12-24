"use client";
import { useRef, useState } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import Lightbox from "yet-another-react-lightbox";
import Zoom from "yet-another-react-lightbox/plugins/zoom";
import Captions from "yet-another-react-lightbox/plugins/captions";
import Counter from "yet-another-react-lightbox/plugins/counter";
import "yet-another-react-lightbox/styles.css";
import "yet-another-react-lightbox/plugins/captions.css";
import "yet-another-react-lightbox/plugins/counter.css";
import Link from "next/link";
import { Shirt, ChevronRight } from "lucide-react";
import { useLightbox } from "@/lib/lightbox-context";
import { useTranslations } from 'next-intl';

export function ImageLightbox() {
  const { visible, images, index, currentItemId, close, leave, setIndex } = useLightbox();
  const t = useTranslations('wardrobe.lightbox');
  const viewer = useTranslations('wardrobe.photoViewer');
  const common = useTranslations('common');
  const [portal, setPortal] = useState<HTMLDivElement | null>(null);
  const opener = useRef<HTMLElement | null>(null);
  const many = images.length > 1;

  const slides = images.map((img) => ({
    src: img.uri,
    alt: img.alt ?? img.itemName ?? "",
    title: img.itemName,
    description: img.itemCategory,
  }));

  const safeIndex = Math.max(0, Math.min(index, images.length - 1));
  const current = images[safeIndex];
  const showChip = !!current?.itemId && current.itemId !== currentItemId;

  // A dialog of its own, so a dialog underneath keeps its focus trap and Escape out of the viewer.
  return (
    <Dialog.Root open={visible} onOpenChange={(next) => { if (!next) close(); }}>
      <Dialog.Portal>
        <Dialog.Content
          ref={setPortal}
          aria-describedby={undefined}
          className="fixed inset-0 z-[60] outline-none"
          onOpenAutoFocus={() => { opener.current = document.activeElement as HTMLElement | null; }}
          onCloseAutoFocus={(event) => { event.preventDefault(); opener.current?.focus({ preventScroll: true }); }}
          onEscapeKeyDown={(event) => { event.preventDefault(); event.stopPropagation(); close(); }}
        >
          <Dialog.Title className="sr-only">{viewer('lightbox')}</Dialog.Title>
          {portal && (
            <Lightbox
              open={visible}
              close={close}
              index={safeIndex}
              slides={slides}
              portal={{ root: portal }}
              on={{
                view: ({ index: newIndex }: { index: number }) => setIndex(newIndex),
              }}
              plugins={many ? [Zoom, Captions, Counter] : [Zoom, Captions]}
              zoom={{ maxZoomPixelRatio: 4, doubleTapDelay: 250, doubleClickDelay: 250 }}
              carousel={{ finite: !many }}
              controller={{ closeOnBackdropClick: true }}
              render={many ? {} : { buttonPrev: () => null, buttonNext: () => null }}
              labels={{ Close: common('close'), Previous: common('previous'), Next: common('next') }}
              counter={{ container: { style: { top: 'calc(16px + env(safe-area-inset-top))', left: 'env(safe-area-inset-left)' } } }}
              styles={{
                root: { pointerEvents: "auto" },
                container: { backgroundColor: "hsl(var(--photo-ink) / 0.95)" },
              }}
              toolbar={{
                buttons: [
                  showChip && current?.itemId ? (
                    <Link
                      key="open-in-wardrobe"
                      href={`/dashboard/wardrobe?item=${current.itemId}`}
                      replace
                      onClick={(event) => {
                        // A new tab leaves this page as it is.
                        if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
                        leave();
                      }}
                      className="yarl__button"
                      style={{
                        display: "inline-flex",
                        alignItems: "center",
                        gap: 6,
                        padding: "8px 14px",
                        marginRight: 8,
                        backgroundColor: "hsl(var(--photo-paper) / 0.95)",
                        color: "hsl(var(--photo-ink))",
                        borderRadius: 999,
                        fontSize: 13,
                        fontWeight: 600,
                        textDecoration: "none",
                      }}
                    >
                      <Shirt size={16} />
                      {t('openInWardrobe')}
                      <ChevronRight size={16} />
                    </Link>
                  ) : null,
                  "close",
                ].filter(Boolean) as React.ReactNode[],
              }}
            />
          )}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
