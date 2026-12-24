'use client';

import { useEffect, useState } from 'react';
import { useSession } from 'next-auth/react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslations, useFormatter } from 'next-intl';
import { z } from 'zod';
import { api } from '@/lib/api';
import { applySessionToken, useSetTokenIfAvailable } from '@/lib/hooks/use-session-token';
import { SettingsPart, WIDE_FIELD, WORD_BUTTON } from '@/components/settings/rows';
import { Input } from '@/components/ui/input';
import { cn } from '@/lib/utils';

const tokenInfo = z.object({
  id: z.string().uuid(), name: z.string(),
  created_at: z.string().datetime({ offset: true }),
  last_used_at: z.string().datetime({ offset: true }).nullable(),
});
const endpoint = '/users/me/access-tokens';

export function AccessTokenSettings() {
  const translate = useTranslations('settings.accessTokens');
  const format = useFormatter();
  const { data: session, status } = useSession();
  useSetTokenIfAvailable();
  const client = useQueryClient();
  const owner = session?.user?.email ?? '';
  const key = ['access-tokens', owner];
  const [name, setName] = useState('');
  const [revealed, setRevealed] = useState<{ owner: string; id: string; token: string } | null>(null);
  useEffect(() => { setRevealed(null); }, [session?.user?.email, status]);
  const [copied, setCopied] = useState(false);
  const [copyFailed, setCopyFailed] = useState(false);
  const query = useQuery({
    queryKey: key,
    queryFn: async () => tokenInfo.array().parse(await api.get<unknown>(endpoint)),
    enabled: status === 'authenticated',
    retry: false,
    meta: { toastsOwnErrors: true },
  });
  const mutation = useMutation({
    gcTime: 0,
    meta: { toastsOwnErrors: true },
    mutationFn: async (action: { name: string } | { id: string }) => {
      applySessionToken(session);
      if ('name' in action) {
        setRevealed(null); setCopied(false); setCopyFailed(false);
        const created = tokenInfo.extend({ token: z.string().startsWith('wbt_') }).parse(await api.post<unknown>(endpoint, action));
        const metadata = tokenInfo.parse(created);
        client.setQueryData<z.infer<typeof tokenInfo>[]>(key, (current) => [metadata, ...(current ?? [])]);
        setRevealed({ owner, id: created.id, token: created.token });
        setName('');
      } else {
        await api.delete(`${endpoint}/${action.id}`);
        if (revealed?.id === action.id) setRevealed(null);
      }
    },
    onSuccess: () => client.invalidateQueries({ queryKey: key }),
  });
  const secret = status === 'authenticated' && revealed?.owner === owner ? revealed : null;
  const date = (value: string) => format.dateTime(new Date(value), { dateStyle: 'medium', timeStyle: 'short', timeZone: Intl.DateTimeFormat().resolvedOptions().timeZone });
  return (
    <SettingsPart title={translate('title')}>
      <form className="flex items-end gap-4 border-b pt-2" onSubmit={(event) => {
        event.preventDefault();
        if (name.trim()) mutation.mutate({ name: name.trim() });
      }}>
        <label className="min-w-0 flex-1"><span className="block text-sm text-muted-foreground">{translate('name')}</span>
          <Input required maxLength={100} className={WIDE_FIELD} value={name} onChange={(event) => setName(event.target.value)} />
        </label>
        <button className={WORD_BUTTON} disabled={mutation.isPending || !name.trim()}>{translate('create')}</button>
      </form>
      {secret && <div className="border-b bg-highlight-soft px-3 pt-3">
        <p className="text-sm">{translate('warning')}</p>
        <Input readOnly aria-label={translate('token')} className={WIDE_FIELD} value={secret.token} autoComplete="off" data-posthog-secret />
        <div className="flex gap-6">
          <button type="button" className={WORD_BUTTON} onClick={async () => {
            try { await navigator.clipboard.writeText(secret.token); setCopied(true); setCopyFailed(false); }
            catch { setCopyFailed(true); }
          }}>{translate(copied ? 'copied' : 'copy')}</button>
          <button type="button" className={cn(WORD_BUTTON, 'text-foreground')} onClick={() => setRevealed(null)}>{translate('dismiss')}</button>
        </div>
      </div>}
      {(query.isError || mutation.isError || copyFailed) && <p role="alert" className="pt-2 text-sm text-destructive">{translate('failed')}</p>}
      {query.isPending && <p role="status" className="pt-2 text-sm text-muted-foreground">{translate('loading')}</p>}
      {query.data?.length === 0 && <p className="pt-2 text-sm text-muted-foreground">{translate('empty')}</p>}
      {query.data && query.data.length > 0 && <ul role="list">{query.data.map((token) => (
        <li key={token.id} aria-label={token.name} className="flex min-h-14 items-center justify-between gap-4 border-b py-2">
          <div className="min-w-0">
            <p className="break-words text-text">{token.name}</p>
            <dl className="grid grid-cols-[auto_1fr] gap-x-2 text-sm text-muted-foreground">
              <dt>{translate('created')}</dt><dd>{date(token.created_at)}</dd>
              <dt>{translate('lastUsed')}</dt><dd>{token.last_used_at ? date(token.last_used_at) : translate('never')}</dd>
            </dl>
          </div>
          <button type="button" className={cn(WORD_BUTTON, 'text-destructive')} disabled={mutation.isPending} onClick={() => mutation.mutate({ id: token.id })}>{translate('revoke')}</button>
        </li>
      ))}</ul>}
    </SettingsPart>
  );
}
