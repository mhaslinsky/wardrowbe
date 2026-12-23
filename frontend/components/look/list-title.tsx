import { ScreenTitle, type Title } from '@/components/look/screen-title';

/** The title line of the closet and the Wishlist; the computer's top bar already leads to the other one. */
export function ListTitle({ titles, action }: { titles: [Title, Title]; action: React.ReactNode }) {
  return (
    <ScreenTitle
      className="gap-x-4 lg:items-end lg:pb-5 lg:[&>a]:hidden lg:[&_h1]:text-display lg:[&_sup]:-top-6"
      titles={titles}
      action={action}
    />
  );
}
