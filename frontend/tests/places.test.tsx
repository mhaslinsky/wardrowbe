import { render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { PhoneNav } from '@/components/phone-nav';
import { TopNav } from '@/components/top-nav';
import { currentPlace, morePlaces, phonePlaces, places, settingsPlaces, topPlaces } from '@/lib/places';

const state = vi.hoisted(() => ({ family: false }));
vi.mock('@/lib/feature-switches', () => ({
  get FAMILY_ENABLED() {
    return state.family;
  },
}));

afterEach(() => {
  state.family = false;
});

// Every address the old side menus and phone bar linked to.
const OLD_ADDRESSES = [
  '', '/wardrobe', '/considering', '/suggest', '/inspiration', '/outfits', '/history', '/family/feed',
  '/analytics', '/learning', '/trips', '/fit-profile', '/selfie', '/family', '/notifications',
].map((path) => `/dashboard${path}`);

it('lists every old menu address exactly once', () => {
  state.family = true;
  const listed = places().map((place) => place.href);
  for (const address of OLD_ADDRESSES) {
    expect(listed.filter((href) => href === address), address).toHaveLength(1);
  }
});

it('reaches every place from the phone bar or More', () => {
  const reachable = [...phonePlaces(), ...morePlaces(), ...settingsPlaces()].map((place) => place.id);
  expect(reachable.sort()).toEqual(places().map((place) => place.id).sort());
});

it('lists Clear out under More, next to Analytics', () => {
  const listed = morePlaces().map((place) => place.href);
  expect(listed[listed.indexOf('/dashboard/analytics') + 1]).toBe('/dashboard/clear-out');
});

it('leaves a switched off feature out of every list', () => {
  for (const list of [places(), phonePlaces(), topPlaces(), morePlaces()]) {
    expect(list.map((place) => place.id).join()).not.toMatch(/family/i);
  }
  state.family = true;
  expect(morePlaces().map((place) => place.id)).toContain('family');
});

describe.each([
  ['/dashboard', 'today', 'today'],
  ['/dashboard/suggest', 'today', 'today'],
  ['/dashboard/plan', 'today', 'today'],
  ['/dashboard/wardrobe', 'closet', 'closet'],
  ['/dashboard/considering', 'closet', 'wishlist'],
  ['/dashboard/considering/import', 'closet', 'wishlist'],
  ['/dashboard/outfits/new', 'build', 'build'],
  ['/dashboard/outfits', 'build', 'build'],
  ['/dashboard/outfits/abc', 'history', 'history'],
  ['/dashboard/history', 'history', 'history'],
  ['/dashboard/inspiration', 'more', 'inspiration'],
  ['/dashboard/more', 'more', 'more'],
  ['/dashboard/settings', 'more', 'more'],
  ['/dashboard/settings/washing', 'more', 'more'],
  ['/dashboard/family/feed', 'more', 'more'],
  ['/dashboard/clear-out', 'more', 'more'],
  ['/dashboard/wardrobes', 'more', 'more'],
])('at %s', (address, phone, top) => {
  it(`marks ${phone} on the phone and ${top} on the computer`, () => {
    expect(currentPlace(address, 'phone')).toBe(phone);
    expect(currentPlace(address, 'top')).toBe(top);
  });
});

it('gives the phone bar five links in keyboard order', () => {
  render(<PhoneNav />);
  const links = screen.getAllByRole('link');
  expect(links.map((link) => link.textContent)).toEqual(['today', 'closet', 'build', 'history', 'more']);
  for (const link of links) expect(link).not.toHaveAttribute('tabindex');
});

it('shows the bottom bar only on the phone and the top bar only on the computer', () => {
  render(<><PhoneNav /><TopNav /></>);
  const [bottom, top] = screen.getAllByRole('navigation');
  expect(bottom).toHaveClass('lg:hidden');
  expect(top.closest('header')).toHaveClass('hidden', 'lg:flex');
});

it('has the top bar in the drawn order, with search opening the closet', () => {
  render(<TopNav />);
  const names = screen.getAllByRole('link').map((link) => link.textContent);
  expect(names).toEqual(['brandName', 'today', 'closet', 'considering', 'build', 'history', 'inspiration', 'more', 'search']);
  expect(screen.getByRole('link', { name: 'search' })).toHaveAttribute('href', '/dashboard/wardrobe?find=1');
});
