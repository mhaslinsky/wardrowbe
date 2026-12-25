import { fireEvent, render, screen, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import AnalyticsPage from '@/app/dashboard/analytics/page';
import LearningPage from '@/app/dashboard/learning/page';
import type { AnalyticsData, WearStats } from '@/lib/hooks/use-analytics';
import type { LearningInsightsData } from '@/lib/hooks/use-learning';

const state = vi.hoisted(() => ({
  analytics: {} as object, learning: {} as object, recomputing: false,
  recompute: vi.fn(), generate: vi.fn(), dismiss: vi.fn(),
}));
vi.mock('next/image', () => ({ default: () => null }));
vi.mock('@/lib/hooks/use-analytics', () => ({ useAnalytics: () => state.analytics }));
vi.mock('@/lib/hooks/use-learning', () => ({
  useLearning: () => state.learning,
  useRecomputeLearning: () => ({ mutate: state.recompute, isPending: state.recomputing }),
  useGenerateInsights: () => ({ mutate: state.generate }),
  useAcknowledgeInsight: () => ({ mutate: state.dismiss }),
}));
vi.mock('@/lib/hooks/use-user', () => ({ useUserTimezone: () => 'UTC' }));
vi.mock('@/lib/hooks/use-translated-constants', () => {
  const same = () => (value: string) => value;
  return { useColorLabel: same, useOccasionLabel: same, useStyleLabel: same, useTypeLabel: same };
});

const piece = (id: string, wears: number, name: string | null = null): WearStats => ({
  id, name, type: 'shirt', primary_color: null, thumbnail_path: null, thumbnail_url: null, wear_count: wears, last_worn_at: null,
});
const week = (day: string, total: number, rate: number) => ({ period: '', period_start: day, total, accepted: 0, rejected: 0, rate });

const analytics: AnalyticsData = {
  wardrobe: { total_items: 141, items_by_status: { ready: 138 }, total_outfits: 62, outfits_this_week: 5, outfits_this_month: 9, acceptance_rate: 58.3, average_rating: 4.2, total_wears: 77 },
  color_distribution: [{ color: 'navy', count: 40, percentage: 28.4 }, { color: 'white', count: 20, percentage: 14.2 }],
  type_distribution: [{ type: 't-shirt', count: 30, percentage: 21.7 }],
  most_worn: [piece('most', 12, 'White tee')], least_worn: [piece('least', 1)], never_worn: [piece('never', 0)],
  acceptance_trend: [week('2026-12-07', 0, 0), week('2026-12-14', 12, 66.7)],
  insights: ['Wear more navy'],
};

const learning: LearningInsightsData = {
  profile: {
    has_learning_data: true, feedback_count: 44, outfits_rated: 6, overall_acceptance_rate: 0.58, average_rating: 4.3,
    average_comfort_rating: null, average_style_rating: null,
    color_preferences: [{ color: 'orange', score: -0.4, interpretation: 'disliked', interpretation_key: 'disliked' }],
    style_preferences: [{ style: 'preppy', score: 0.6 }, { style: 'bold', score: -0.2 }],
    occasion_patterns: [{ occasion: 'office', preferred_colors: ['navy', 'gray'], success_rate: 0.5 }],
    weather_preferences: [], last_computed_at: null,
  },
  best_pairs: [],
  insights: [{ id: 'one', category: 'color', insight_type: 'positive', title: 'You love cream', description: 'Often worn', confidence: 0.73, created_at: '' }],
  preference_suggestions: { updated: true, suggestions: { suggested_favorite_colors: ['brown', 'cream', 'white', 'orange', 'navy'], suggested_avoid_colors: ['red'] } },
};

beforeEach(() => {
  vi.clearAllMocks();
  state.recomputing = false;
  state.analytics = { data: analytics, isLoading: false, isError: false };
  state.learning = { data: learning, isLoading: false, isError: false };
});

const part = (name: string) => within(screen.getByRole('region', { name }));

describe.each([
  ['analytics', AnalyticsPage, 'analytics'],
  ['learning', LearningPage, 'aiLearning'],
] as const)('%s', (page, Page, title) => {
  it('keeps its title and the way back while loading and after a failure', () => {
    state[page] = { isLoading: true, isError: false };
    const { rerender } = render(<Page />);
    expect(screen.getByRole('status')).toHaveTextContent('loading');
    state[page] = { isLoading: false, isError: true };
    rerender(<Page />);
    expect(screen.getByText('loadError')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'retry' })).toBeInTheDocument();
    expect(screen.getByRole('heading', { level: 1, name: title })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'backToMore' })).toHaveAttribute('href', '/dashboard/more');
  });
});

describe('analytics numbers', () => {
  it('shows every total, insight and list', () => {
    render(<AnalyticsPage />);
    for (const total of ['141', '62', '77']) expect(screen.getByText(total)).toBeInTheDocument();
    expect(part('insights.title').getByText('Wear more navy')).toBeInTheDocument();
    expect(part('insights.itemTypes.title').getByText('30')).toBeInTheDocument();
    expect(part('insights.mostWorn.title').getByRole('link', { name: 'White tee' })).toHaveAttribute('href', '/dashboard/wardrobe?item=most');
    expect(part('insights.neverWorn.title').getByRole('link', { name: 'shirt' })).toHaveAttribute('href', '/dashboard/wardrobe?item=never');
  });

  it('writes how many suggestions a week had and leaves a week without any at zero', () => {
    render(<AnalyticsPage />);
    const [quiet, busy] = part('insights.acceptanceTrend.title').getAllByRole('listitem');
    expect(quiet).toHaveTextContent('Dec 70');
    expect(busy).toHaveTextContent('Dec 1412 · percent');
  });

  it('leads from the line about pieces without a wear to Clear out, and from no other', () => {
    state.analytics = { data: { ...analytics, insight_items: [{ key: 'insightNeverWorn', params: { count: 3 } }, { key: 'insightStartAdding', params: {} }] }, isLoading: false, isError: false };
    render(<AnalyticsPage />);
    expect(part('insights.title').getAllByRole('link')).toEqual([part('insights.title').getByRole('link', { name: 'insightNeverWorn' })]);
    expect(part('insights.title').getByRole('link')).toHaveAttribute('href', '/dashboard/clear-out');
  });

  it('says what is missing when the closet is empty', () => {
    state.analytics = { data: { ...analytics, color_distribution: [], type_distribution: [], most_worn: [], least_worn: [], never_worn: [], acceptance_trend: [], insights: [] }, isLoading: false, isError: false };
    render(<AnalyticsPage />);
    for (const list of ['colorDistribution', 'itemTypes', 'mostWorn', 'leastWorn', 'neverWorn']) {
      expect(screen.getByText(`insights.${list}.noData`)).toBeInTheDocument();
    }
    expect(screen.queryByText('insights.title')).not.toBeInTheDocument();
    expect(screen.queryByText('insights.acceptanceTrend.title')).not.toBeInTheDocument();
  });
});

describe('what the AI learned', () => {
  it('recomputes, asks for insights and dismisses one', () => {
    render(<LearningPage />);
    fireEvent.click(screen.getByRole('button', { name: 'recompute' }));
    expect(state.recompute).toHaveBeenCalledOnce();
    fireEvent.click(screen.getByRole('button', { name: 'styleInsights.generate' }));
    expect(state.generate).toHaveBeenCalledOnce();
    fireEvent.click(screen.getByRole('button', { name: 'dismiss: You love cream' }));
    expect(state.dismiss).toHaveBeenCalledWith('one');
  });

  it('cannot recompute twice at once', () => {
    state.recomputing = true;
    render(<LearningPage />);
    expect(screen.getByRole('button', { name: 'recompute' })).toBeDisabled();
  });

  it('names the colors of an occasion and every suggested color', () => {
    render(<LearningPage />);
    expect(part('occasionPatterns.title').getAllByRole('img').map((swatch) => swatch.getAttribute('aria-label'))).toEqual(['navy', 'gray']);
    const favorites = screen.getByRole('list', { name: 'suggestedUpdates.addToFavorites' });
    expect(within(favorites).getAllByRole('listitem').map((color) => color.textContent)).toEqual(['brown', 'cream', 'white', 'orange', 'navy']);
    expect(favorites).toHaveClass('flex-wrap');
    expect(within(screen.getByRole('list', { name: 'suggestedUpdates.addToAvoid' })).getByText('red')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'suggestedUpdates.updatePreferences' })).toHaveAttribute('href', '/dashboard/settings/colors');
  });

  it('offers suggestions and a first computation when nothing is learned', () => {
    state.learning = { data: { ...learning, profile: { ...learning.profile, has_learning_data: false } }, isLoading: false, isError: false };
    render(<LearningPage />);
    expect(screen.getByRole('link', { name: 'noData.getOutfitSuggestions' })).toHaveAttribute('href', '/dashboard/suggest');
    fireEvent.click(screen.getByRole('button', { name: 'noData.computeNow' }));
    expect(state.recompute).toHaveBeenCalledOnce();
    expect(screen.queryByText('stats.feedbackGiven')).not.toBeInTheDocument();
  });
});
