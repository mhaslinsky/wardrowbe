import { Loader2, Plus } from 'lucide-react';
import { useTranslations } from 'next-intl';
import { WORD_BUTTON } from '@/components/settings/rows';
import { Button } from '@/components/ui/button';
import { DialogContent, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from '@/components/ui/dialog';
import { cn } from '@/lib/utils';

/** The words that open an add dialog, below the list it adds to. */
export function AddTrigger({ label }: { label: string }) {
  return (
    <DialogTrigger className={cn(WORD_BUTTON, 'mt-1')}>
      <Plus aria-hidden="true" className="h-4 w-4" />
      {label}
    </DialogTrigger>
  );
}

/** An add form as a dialog: title, rows, and the two answers. */
export function AddForm({ title, submit, busy, onSubmit, onCancel, children }: {
  title: string;
  submit: string;
  busy: boolean;
  onSubmit: (event: React.FormEvent) => void;
  onCancel: () => void;
  children: React.ReactNode;
}) {
  const common = useTranslations('common');
  return (
    <DialogContent aria-describedby={undefined} className="max-h-[90dvh] overflow-y-auto p-4 sm:rounded-none sm:p-6 [&>button]:right-1 [&>button]:top-1 [&>button]:p-3.5">
      <form onSubmit={onSubmit} className="min-w-0">
        <DialogHeader>
          <DialogTitle className="pr-10 text-left text-title font-normal uppercase tracking-[0.05em]">{title}</DialogTitle>
        </DialogHeader>
        <div className="mt-4 border-t">{children}</div>
        <DialogFooter className="gap-2 pt-6">
          <Button type="button" variant="ghost" className="h-11" onClick={onCancel} disabled={busy}>{common('cancel')}</Button>
          <Button type="submit" className="h-11" disabled={busy}>
            {busy && <Loader2 aria-hidden="true" className="mr-2 h-4 w-4 animate-spin" />}
            {busy ? common('adding') : submit}
          </Button>
        </DialogFooter>
      </form>
    </DialogContent>
  );
}
