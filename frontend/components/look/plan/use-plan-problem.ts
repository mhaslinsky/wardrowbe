import { useTranslations } from 'next-intl';
import { previewErrorCode as errorCode } from '@/lib/hooks/use-outfit-preview';

/** Why an outfit could not be planned. */
export function usePlanProblem() {
  const t = useTranslations('outfits.plan');
  const to = useTranslations('outfits');
  return (error: unknown) => {
    switch (errorCode(error)) {
      case 'OUTFIT_MARKED_NEVER': return t('never');
      case 'OUTFIT_ITEM_OWNERSHIP': return t('unavailable');
      case 'DAY_LOGGED': return to('detail.alreadyLogged');
      default: return t('failed');
    }
  };
}
