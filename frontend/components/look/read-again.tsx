import { useTranslations } from 'next-intl';
import { Button } from '@/components/ui/button';

export function ReadAgain({ message, onRetry }: { message: string; onRetry: () => void }) {
  const common = useTranslations('common');
  return (
    <div role="alert" className="flex flex-wrap items-center gap-3 py-2">
      <p>{message}</p>
      <Button variant="outline" className="h-11" onClick={onRetry}>{common('tryAgain')}</Button>
    </div>
  );
}
