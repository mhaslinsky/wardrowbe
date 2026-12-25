import { redirect } from 'next/navigation';

// Pairings is gone; an old link leads to where a look is made around a piece.
export default function PairingsPage() {
  redirect('/dashboard/suggest');
}
