'use client';

import { useState } from 'react';
import Link from 'next/link';
import { useTranslations } from 'next-intl';
import type { ConsideringEvidence } from '@/lib/hooks/use-considering-evidence';
import { useItem } from '@/lib/hooks/use-items';

function OwnedLink({ id }: { id: string }) {
  const unnamed = useTranslations('wardrobe.considering')('unnamed');
  const item = useItem(id).data;
  return <li><Link className="flex min-h-11 items-center underline" href={`/dashboard/wardrobe?item=${encodeURIComponent(id)}`}>{item?.name || unnamed}</Link></li>;
}

export function FitEvidencePanel({ evidence, failed }: { evidence: ConsideringEvidence | undefined; failed: boolean }) {
  const t = useTranslations('wardrobe.considering.page');
  const common = useTranslations('common');
  const [open, setOpen] = useState(false);

  function body() {
    if (failed) return <p role="alert">{t('evidenceFailed')}</p>;
    if (!evidence) return <p role="status">{common('loading')}</p>;
    const sizes = Array.from(new Set(evidence.facts
      .filter((fact) => evidence.size.recommended_size_fact_ids.includes(fact.fact_id))
      .map((fact) => evidence.sources[fact.source_id]?.excerpt)
      .filter(Boolean)));
    const duplicates = evidence.duplicates.matches.map((row) => row.item_id);
    const sameFabric = evidence.feel.references.map((row) => row.item_id);
    const list = (heading: string, ids: string[]) => ids.length > 0 && (
      <div>
        <h3 className="font-semibold">{heading}</h3>
        <ul>{ids.map((id) => <OwnedLink key={id} id={id} />)}</ul>
      </div>
    );
    return <>
      <p>{evidence.size.status === 'known' && sizes.length ? t('profileSize', { size: sizes.join(', ') })
        : evidence.size.status === 'conflict' ? t('sizeConflict') : t('sizeUnknown')}</p>
      <p>{evidence.skip.status === 'match' ? t('onSkipList') : t('noSkipMatch')}</p>
      {evidence.feel.fiber_notes.map((note) => note.quote && <p key={note.source_id}>“{note.quote}”</p>)}
      {list(t('duplicates'), duplicates)}
      {list(t('sameFabric'), sameFabric)}
    </>;
  }

  return (
    <div>
      <button type="button" aria-expanded={open} onClick={() => setOpen(!open)} className="min-h-11 text-label font-semibold uppercase underline">
        {t('evidence')}
      </button>
      {open && <div className="space-y-2 text-sm">{body()}</div>}
    </div>
  );
}
