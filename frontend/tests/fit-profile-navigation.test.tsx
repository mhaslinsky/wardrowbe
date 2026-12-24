import { render, screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import MorePage from '@/app/dashboard/more/page';
import { PhoneNav } from '@/components/phone-nav';
import { TopNav } from '@/components/top-nav';

vi.mock('next/navigation', () => ({ usePathname: () => '/dashboard/fit-profile', useRouter: () => ({}), useSearchParams: () => new URLSearchParams() }));
vi.mock('@/lib/hooks/use-auth', () => ({ useAuth: () => ({ user: null }) }));
vi.mock('@/lib/hooks/use-auth-config', () => ({ useAuthConfig: () => ({ data: undefined }) }));
vi.mock('@/components/locale-switcher', () => ({ LocaleSwitcher: () => null }));

it('links to the fit page from More', () => {
  render(<MorePage />);
  expect(screen.getByRole('link', { name: 'fit' })).toHaveAttribute('href', '/dashboard/fit-profile');
});
it('marks More as the current place on the fit page, in both bars', () => {
  render(<><PhoneNav /><TopNav /></>);
  const marked = screen.getAllByRole('link', { current: 'page' });
  expect(marked.map((link) => link.textContent)).toEqual(['more', 'more']);
});
