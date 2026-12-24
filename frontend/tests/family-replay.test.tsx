import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import FamilyPage from '@/app/dashboard/family/page';
import { secretSelector } from '@/lib/posthog';
import type { Family } from '@/lib/types';

vi.mock('@/lib/feature-switches', () => ({ PAIRINGS_ENABLED: false, FAMILY_ENABLED: true }))

const familyQuery = vi.hoisted(() => ({ data: undefined as Family | undefined }));

vi.mock('@/lib/hooks/use-family', async (importOriginal) => ({
  ...await importOriginal<typeof import('@/lib/hooks/use-family')>(),
  useFamily: () => familyQuery,
  useCurrentFamilyMember: () => ({ member: undefined, isPending: false, isError: false }),
}));

function renderFamily(data?: Family) {
  familyQuery.data = data;
  render(
    <QueryClientProvider client={new QueryClient()}>
      <FamilyPage />
    </QueryClientProvider>,
  );
}

it('marks the family dashboard invite input as a secret', () => {
  renderFamily();
  fireEvent.click(screen.getByRole('button', { name: 'joinFamily' }));
  expect(screen.getByLabelText('inviteCode').matches(secretSelector)).toBe(true);
});

it('marks the invite code displayed on the family dashboard as a secret', () => {
  renderFamily({
    id: 'family-1',
    name: 'My family',
    invite_code: 'JOIN1234',
    members: [],
    pending_invites: [],
    created_at: '2026-12-16T00:00:00Z',
  });
  expect(screen.getByText('JOIN1234').matches(secretSelector)).toBe(true);
});
