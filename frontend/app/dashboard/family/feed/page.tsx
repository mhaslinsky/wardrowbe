'use client';

import { redirect } from 'next/navigation';
import { FAMILY_ENABLED } from '@/lib/feature-switches';
import { useState } from 'react';
import {
  Loader2,
  Users,
  Star,
  Shirt,
  Settings,
} from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Avatar, AvatarFallback, AvatarImage } from '@/components/ui/avatar';
import { Skeleton } from '@/components/ui/skeleton';
import {
  useCurrentFamilyMember,
  useFamily,
  useFamilyWears,
  type FamilyFeedEntry,
} from '@/lib/hooks/use-family';
import { useOccasionLabel, useTypeLabel } from '@/lib/hooks/use-translated-constants';
import { FamilyRatingForm, FamilyRatingsDisplay } from '@/components/family-ratings';
import Image from 'next/image';
import { garmentImageUrl } from '@/lib/garment-image';
import Link from 'next/link';
import { useLocale, useTranslations } from 'next-intl';
import { formatDate } from '@/lib/utils';
import { StarRatingDisplay } from '@/components/shared/star-rating';

function getInitials(name: string) {
  return name
    .split(' ')
    .map((word) => word[0])
    .join('')
    .toUpperCase()
    .slice(0, 2);
}

function FeedWearCard({
  entry,
  currentMemberId,
  memberName,
}: {
  entry: FamilyFeedEntry;
  currentMemberId?: string;
  memberName: string;
}) {
  const typeLabel = useTypeLabel();
  const t = useTranslations('family');
  const tc = useTranslations('common');
  const occasionLabel = useOccasionLabel();
  const locale = useLocale();
  const [showRatingForm, setShowRatingForm] = useState(false);
  const myRating = entry.family_ratings.find((rating) => rating.user_id === currentMemberId);
  const ratingCount = entry.family_ratings.length;

  return (
    <Card className="overflow-hidden" data-testid="family-wear">
      <CardContent className="p-4 space-y-3">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2 min-w-0">
            {entry.name && <span className="text-sm font-medium truncate">{entry.name}</span>}
            {entry.occasion && (
              <Badge variant="secondary" className="capitalize text-xs">
                {occasionLabel(entry.occasion)}
              </Badge>
            )}
          </div>
          <span className="text-xs text-muted-foreground flex-shrink-0">
            {formatDate(entry.local_date, locale, {
              month: 'short',
              day: 'numeric',
              year: 'numeric',
            })}
          </span>
        </div>

        <div className="flex gap-2">
          {entry.items.map((item) => (
            <div
              key={item.id}
              className="w-20 h-20 rounded-lg bg-muted overflow-hidden relative border shadow-sm"
            >
              {garmentImageUrl(item, 'small') ? (
                <Image
                  src={garmentImageUrl(item, 'small')!}
                  alt={item.name || typeLabel(item.type)}
                  fill
                  className="object-contain"
                  sizes="80px"
                />
              ) : (
                <div className="w-full h-full flex items-center justify-center text-xs text-muted-foreground">
                  {typeLabel(item.type)}
                </div>
              )}
            </div>
          ))}
        </div>

        {/* Family ratings summary */}
        {ratingCount > 0 && (
          <div className="flex items-center gap-2 text-sm">
            <Users className="h-4 w-4 text-muted-foreground" />
            <StarRatingDisplay
              value={Math.round(entry.family_rating_average ?? 0)}
              starClassName="h-4 w-4"
            />
            <span className="text-muted-foreground text-xs">
              {t('feed.ratingCount', { count: ratingCount })}
            </span>
          </div>
        )}

        {/* All family ratings */}
        <FamilyRatingsDisplay
          ratings={entry.family_ratings}
          outfitId={entry.outfit_id}
          currentUserId={currentMemberId}
          onRemoved={() => setShowRatingForm(false)}
        />

        {/* Rating action */}
        {!myRating ? (
          showRatingForm ? (
            <div className="pt-2 border-t">
              <FamilyRatingForm
                outfitId={entry.outfit_id}
                onSuccess={() => setShowRatingForm(false)}
              />
            </div>
          ) : (
            <Button
              size="sm"
              variant="outline"
              className="w-full"
              onClick={() => setShowRatingForm(true)}
            >
              <Star className="h-4 w-4 mr-2" />
              {t('feed.rateOutfit', { member: memberName })}
            </Button>
          )
        ) : (
          <div className="flex items-center justify-between pt-2 border-t">
            <div className="flex items-center gap-2 text-sm">
              <span className="text-muted-foreground">{t('ratings.yourRating')}</span>
              <StarRatingDisplay value={myRating.rating} starClassName="h-4 w-4" />
              {myRating.comment && (
                <span className="text-xs text-muted-foreground truncate max-w-[200px]">
                  &ldquo;{myRating.comment}&rdquo;
                </span>
              )}
            </div>
            <Button
              size="sm"
              variant="ghost"
              className="text-xs"
              onClick={() => setShowRatingForm(!showRatingForm)}
            >
              {tc('edit')}
            </Button>
          </div>
        )}

        {/* Show edit form when editing existing rating */}
        {myRating && showRatingForm && (
          <div className="pt-2 border-t">
            <FamilyRatingForm
              outfitId={entry.outfit_id}
              existingRating={myRating}
              onSuccess={() => setShowRatingForm(false)}
            />
          </div>
        )}
      </CardContent>
    </Card>
  );
}

function NoFamilyState() {
  const t = useTranslations('family');
  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">{t('feed.title')}</h1>
        <p className="text-muted-foreground">
          {t('feed.subtitle')}
        </p>
      </div>

      <div className="flex flex-col items-center justify-center py-16 px-4 text-center">
        <div className="rounded-full bg-muted p-6 mb-4">
          <Users className="h-12 w-12 text-muted-foreground" />
        </div>
        <h3 className="text-lg font-semibold mb-2">{t('feed.noFamily.title')}</h3>
        <p className="text-muted-foreground mb-6 max-w-sm">
          {t('feed.noFamily.description')}
        </p>
        <Button asChild>
          <Link href="/dashboard/family">
            <Users className="mr-2 h-4 w-4" />
            {t('feed.noFamily.setUpFamily')}
          </Link>
        </Button>
      </div>
    </div>
  );
}

function FeedContent() {
  const t = useTranslations('family');
  const te = useTranslations('errors');
  const { data: family, isLoading: familyLoading } = useFamily();
  const {
    member: currentMember,
    isPending: memberPending,
    isError: memberError,
  } = useCurrentFamilyMember(family);
  // Until the current member is known, filtering on it would list the user among the others
  // and auto-select their own feed.
  const otherMembers =
    memberPending || memberError
      ? []
      : (family?.members.filter((m) => m.id !== currentMember?.id) ?? []);

  const [selectedMember, setSelectedMember] = useState<string | undefined>(undefined);

  // Auto-select first member when family loads
  const activeMemberId = selectedMember ?? (otherMembers.length > 0 ? otherMembers[0].id : undefined);
  const { data, isLoading } = useFamilyWears(activeMemberId);

  const selectedMemberInfo = otherMembers.find((m) => m.id === activeMemberId);

  if (familyLoading || memberPending) {
    return (
      <div className="flex items-center justify-center py-16">
        <Loader2 className="h-8 w-8 animate-spin text-muted-foreground" />
      </div>
    );
  }

  if (!family) {
    return <NoFamilyState />;
  }

  if (memberError) {
    return <div className="text-center py-8 text-danger">{te('pageLoad.title')}</div>;
  }

  if (otherMembers.length === 0) {
    return (
      <div className="space-y-6">
        <div className="flex items-center justify-between">
          <div>
            <h1 className="text-2xl font-bold tracking-tight">{t('feed.title')}</h1>
            <p className="text-muted-foreground">
              {t('feed.subtitle')}
            </p>
          </div>
          <Button variant="outline" size="sm" asChild>
            <Link href="/dashboard/family">
              <Settings className="h-4 w-4 mr-2" />
              {t('feed.noMembers.manageFamily')}
            </Link>
          </Button>
        </div>

        <div className="flex flex-col items-center justify-center py-16 px-4 text-center">
          <div className="rounded-full bg-muted p-6 mb-4">
            <Users className="h-12 w-12 text-muted-foreground" />
          </div>
          <h3 className="text-lg font-semibold mb-2">{t('feed.noMembers.title')}</h3>
          <p className="text-muted-foreground mb-6 max-w-sm">
            {t('feed.noMembers.description')}
          </p>
          <Button asChild>
            <Link href="/dashboard/family">
              {t('feed.noMembers.inviteMembers')}
            </Link>
          </Button>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">{t('feed.title')}</h1>
          <p className="text-muted-foreground">
            {t('feed.subtitle')}
          </p>
        </div>
        <Button variant="outline" size="sm" asChild>
          <Link href="/dashboard/family">
            <Settings className="h-4 w-4 mr-2" />
            {t('feed.noMembers.manageFamily')}
          </Link>
        </Button>
      </div>

      {/* Member selector */}
      <div className="flex gap-3 overflow-x-auto pb-2">
        {otherMembers.map((member) => (
          <button
            key={member.id}
            type="button"
            onClick={() => setSelectedMember(member.id)}
            className={`flex flex-col items-center gap-1.5 p-3 rounded-xl border-2 transition-all flex-shrink-0 min-w-[80px] ${
              activeMemberId === member.id
                ? 'border-primary bg-primary/5 shadow-sm'
                : 'border-transparent hover:border-muted-foreground/20 hover:bg-muted/50'
            }`}
          >
            <Avatar className="h-12 w-12">
              <AvatarImage src={member.avatar_url} />
              <AvatarFallback>{getInitials(member.display_name)}</AvatarFallback>
            </Avatar>
            <span className={`text-xs font-medium truncate max-w-[72px] ${
              activeMemberId === member.id ? 'text-primary' : 'text-muted-foreground'
            }`}>
              {member.display_name.split(' ')[0]}
            </span>
          </button>
        ))}
      </div>

      {/* Outfits feed */}
      {isLoading ? (
        <div className="grid gap-4 md:grid-cols-2">
          {[1, 2, 3, 4].map((placeholder) => (
            <Card key={placeholder}>
              <CardContent className="p-4 space-y-3">
                <div className="flex gap-2">
                  <Skeleton className="h-5 w-20" />
                  <Skeleton className="h-5 w-16" />
                </div>
                <div className="flex gap-2">
                  <Skeleton className="h-20 w-20 rounded-lg" />
                  <Skeleton className="h-20 w-20 rounded-lg" />
                  <Skeleton className="h-20 w-20 rounded-lg" />
                </div>
                <Skeleton className="h-9 w-full" />
              </CardContent>
            </Card>
          ))}
        </div>
      ) : !data || data.entries.length === 0 ? (
        <div className="flex flex-col items-center justify-center py-12 px-4 text-center">
          <Shirt className="h-10 w-10 text-muted-foreground mb-3" />
          <h3 className="text-base font-semibold mb-1">{t('feed.noOutfits.title')}</h3>
          <p className="text-sm text-muted-foreground max-w-xs">
            {t('feed.noOutfits.description', { member: selectedMemberInfo?.display_name ?? t('feed.unknownMember') })}
          </p>
        </div>
      ) : (
        <div className="grid gap-4 md:grid-cols-2">
          {data.entries.map((entry) => (
            <FeedWearCard
              key={entry.wear_id}
              entry={entry}
              currentMemberId={currentMember?.id}
              memberName={selectedMemberInfo?.display_name.split(' ')[0] ?? t('feed.unknownMemberShort')}
            />
          ))}
        </div>
      )}

    </div>
  );
}

function FamilyFeedScreen() {
  return <FeedContent />;
}

export default function FamilyFeedPage() {
  if (!FAMILY_ENABLED) redirect('/dashboard/more');
  return <FamilyFeedScreen />;
}
