'use client';

import { Bot, Calendar, Edit3, Zap } from 'lucide-react';
import { useTranslations } from 'next-intl';

import { Badge } from '@/components/ui/badge';
import type { OutfitSource } from '@/lib/hooks/use-outfits';

export function SourceBadge({ source }: { source: OutfitSource }) {
  const t = useTranslations('constants.outfitSources');
  const config: Record<OutfitSource, { icon: typeof Calendar; label: string; className: string }> = {
    scheduled: {
      icon: Calendar,
      label: t('scheduled'),
      className: 'bg-primary/10 text-primary border-primary/20',
    },
    on_demand: {
      icon: Zap,
      label: t('onDemand'),
      className: 'bg-muted text-foreground border-border',
    },
    manual: {
      icon: Edit3,
      label: t('manual'),
      className: 'bg-muted text-foreground border-border',
    },
    pairing: {
      icon: Zap,
      label: t('pairing'),
      className: 'bg-muted text-foreground border-border',
    },
    external: {
      icon: Bot,
      label: t('external'),
      className: 'bg-muted text-foreground border-border',
    },
  };

  const { icon: Icon, label, className } = config[source];

  return (
    <Badge variant="outline" className={className}>
      <Icon className="h-3 w-3 mr-1" />
      {label}
    </Badge>
  );
}
