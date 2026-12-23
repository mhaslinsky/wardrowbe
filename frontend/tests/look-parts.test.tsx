import { clothesClass } from '@/components/look/tile';
import { readFileSync } from 'node:fs';
import postcss from 'postcss';
import tailwindcss from 'tailwindcss';
import { fireEvent, render, screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { ActionBar } from '@/components/look/action-bar';
import { ClothesBand } from '@/components/look/clothes-band';
import { PieceCaption } from '@/components/look/piece-caption';
import { ScreenTitle } from '@/components/look/screen-title';
import { cn } from '@/lib/utils';

it('shows two actions, the main one filled, and runs them', () => {
  const press = vi.fn();
  render(<ActionBar first={{ label: 'Search', onClick: press }} second={{ label: 'Filter', href: '/x', main: true }} />);
  fireEvent.click(screen.getByRole('button', { name: 'Search' }));
  expect(press).toHaveBeenCalledOnce();
  expect(screen.getByRole('button', { name: 'Search' })).not.toHaveClass('bg-primary');
  expect(screen.getByRole('link', { name: 'Filter' })).toHaveClass('bg-primary');
});

it('allows either action to be missing, and draws nothing with neither', () => {
  const view = render(<ActionBar second={{ label: 'Save', disabled: true, href: '/x' }} />);
  expect(screen.getAllByRole('button')).toHaveLength(1);
  expect(screen.getByRole('button', { name: 'Save' })).toBeDisabled();
  view.rerender(<ActionBar />);
  expect(view.container).toBeEmptyDOMElement();
});

it('puts one plate band behind a row of pieces', () => {
  render(<ClothesBand aria-label="pieces"><span>one</span><span>two</span></ClothesBand>);
  expect(screen.getByLabelText('pieces')).toHaveClass('bg-plate', 'flex');
  expect(screen.getByLabelText('pieces').children).toHaveLength(2);
});

it('captions a piece, with or without a brand', () => {
  const view = render(<PieceCaption brand="Levis" name="Gray jeans" extra="Worn 4" />);
  expect(view.container.textContent).toBe('LevisWorn 4Gray jeans');
  view.rerender(<PieceCaption name="Gray jeans" />);
  expect(view.container.textContent).toBe('Gray jeans');
});

it('names the screen and links to its neighbor', () => {
  render(<ScreenTitle titles={[{ label: 'Closet', count: 179 }, { label: 'Wishlist', count: 0, href: '/w' }]} action={<button type="button">View</button>} />);
  expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('Closet179');
  expect(screen.getByRole('link', { name: /Wishlist/ })).toHaveTextContent('Wishlist0');
  expect(screen.getByRole('button', { name: 'View' })).toBeInTheDocument();
});

it('keeps a named size beside a color, and lets a later size win', () => {
  for (const size of ['label', 'action', 'text', 'title', 'display']) {
    expect(cn(`text-${size}`, 'text-highlight')).toBe(`text-${size} text-highlight`);
  }
  expect(cn('text-label', 'text-title')).toBe('text-title');
});

it('builds the named sizes and the photo colors', async () => {
  const classes = 'text-label text-action text-text text-title text-display text-photo-ink bg-photo-paper';
  const config = { ...require('../tailwind.config.js'), content: [{ raw: classes }] };
  const output = (await postcss([tailwindcss(config)]).process('@tailwind utilities;', { from: undefined })).css;
  for (const size of ['11px', '13px', '15px', '20px', '44px']) expect(output).toContain(`font-size: ${size}`);
  expect(output).toContain('hsl(var(--photo-ink)');
  expect(output).toContain('hsl(var(--photo-paper)');
  const sheet = readFileSync('app/globals.css', 'utf8');
  expect(sheet.match(/--palette-photo-ink:/g)).toHaveLength(1);
  expect(sheet.match(/--palette-photo-paper:/g)).toHaveLength(1);
});

it.each([
  ['/photos/images/u/a_thumb.webp', 'clothes-picture clothes-lifted'],
  ['/photos/images/u/a.png?expires=1&sig=x.jpg', 'clothes-picture clothes-lifted'],
  ['/photos/images/u/a_medium.jpg', 'clothes-picture'],
])('lifts only a see-through picture: %s', (src, classes) => {
  expect(clothesClass(src)).toBe(classes);
});
