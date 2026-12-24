import { render, screen } from '@testing-library/react';
import { expect, it } from 'vitest';
import { PlaceScreen } from '@/components/look/place-screen';

it.each([['trips', false], ['selfie', false], ['inspiration', true]])('leads from %s back to More', (place, inTopBar) => {
  render(<PlaceScreen place={place} title="Title" form={<p>Form</p>}><p>Results</p></PlaceScreen>);
  const back = screen.getByRole('link', { name: 'backToMore' });
  expect(back).toHaveAttribute('href', '/dashboard/more');
  // The computer's top bar already leads to this place, so More is not the way back there.
  expect(back.classList.contains('lg:hidden')).toBe(inTopBar);
  expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('Title');
});
