import { fireEvent, screen } from '@testing-library/react';

export function openItemMenu() {
  if (!screen.queryByRole('menu')) {
    fireEvent.keyDown(screen.getByTitle(/^(More actions|titles\.moreActions)$/), { key: 'Enter' });
  }
  return screen.getByRole('menu');
}

export function itemAction(name: string) {
  openItemMenu();
  return screen.getByRole('menuitem', { name });
}
