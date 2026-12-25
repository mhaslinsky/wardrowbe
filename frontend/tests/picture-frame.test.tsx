import { fireEvent, render, screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { BoxedPicture, FramedPicture, PICTURE_ASPECT, PICTURE_RATIO } from '@/components/look/outfit/picture-frame';
import { LightboxProvider } from '@/lib/lightbox-context';

vi.mock('next/image', () => ({ default: ({ fill, unoptimized, ...props }: any) => <img {...props} /> }));

function load(width: number, height: number) {
  const image = screen.getByRole('img');
  Object.defineProperty(image, 'naturalWidth', { value: width });
  Object.defineProperty(image, 'naturalHeight', { value: height });
  fireEvent.load(image);
  return image;
}

it('is six wide and nine tall, in numbers and in the class', () => {
  expect(PICTURE_RATIO).toBeCloseTo(6 / 9);
  const [width, height] = PICTURE_ASPECT.match(/\d+/g)!.map(Number);
  expect(width / height).toBeCloseTo(PICTURE_RATIO);
});

it.each([
  ['a wide', true, 1600, 900, 16 / 9],
  ['an older 3:4', true, 900, 1200, 3 / 4],
  ['a 2:3', true, 800, 1200, 2 / 3],
  ['a narrower', true, 900, 1600, 9 / 16],
  ['the own wide', false, 1600, 900, 16 / 9],
  ['the own tall', false, 900, 1600, 9 / 16],
])('shows all of %s picture, in a box it fills', (_name, drawn, width, height, ratio) => {
  const { container, unmount } = render(<LightboxProvider><FramedPicture src="/small.jpg" full="/large.jpg" alt="look" drawn={drawn} /></LightboxProvider>);
  const image = load(width, height);
  expect(image).toHaveClass('object-contain');
  expect(Number((container.firstElementChild as HTMLElement).style.getPropertyValue('--ratio'))).toBeCloseTo(ratio);
  unmount();

  render(<BoxedPicture src="/small.jpg" alt="look" drawn={drawn} />);
  const boxed = load(width, height);
  expect(boxed).toHaveClass('object-contain');
  expect(Number(boxed.parentElement!.style.aspectRatio)).toBeCloseTo(ratio);
});

it('keeps the empty frame in the one shape, with what is happening', () => {
  const { container } = render(<FramedPicture alt="look" drawn drawing />);
  expect(Number((container.firstElementChild as HTMLElement).style.getPropertyValue('--ratio'))).toBeCloseTo(2 / 3);
  expect(screen.getByRole('status')).toHaveTextContent('drawingdrawingTime');
});
