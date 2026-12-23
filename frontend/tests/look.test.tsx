import { readFileSync } from 'node:fs';
import postcss from 'postcss';
import tailwindcss from 'tailwindcss';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { Header } from '@/components/header';
import { LookSettings } from '@/components/look-settings';
import { ThemeProvider } from '@/components/theme-provider';
import { ACCENT_STORAGE_KEY, LOOK_BACKGROUNDS, accentScript } from '@/lib/look';

vi.mock('@/components/locale-switcher', () => ({ LocaleSwitcher: () => null }));
vi.mock('@/lib/hooks/use-auth', () => ({ useAuth: () => ({ user: null }) }));
vi.mock('@/lib/hooks/use-auth-config', () => ({ useAuthConfig: () => ({ data: undefined }) }));

const root = document.documentElement;

function app(children: React.ReactNode) {
  return render(
    <ThemeProvider attribute="class" defaultTheme="system" enableSystem>
      {children}
    </ThemeProvider>
  );
}

// What the head script does before React runs.
function firstPaint() {
  new Function(accentScript())();
}

beforeEach(() => {
  const values = new Map<string, string>();
  vi.stubGlobal('localStorage', {
    getItem: (key: string) => values.get(key) ?? null,
    setItem: (key: string, value: string) => void values.set(key, value),
  });
  root.className = '';
  root.removeAttribute('data-accent');
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('Look settings', () => {
  it('changes the page at once and keeps the choice over a reload', () => {
    const view = app(<LookSettings />);
    fireEvent.click(screen.getByRole('radio', { name: 'modes.dark' }));
    fireEvent.click(screen.getByRole('radio', { name: 'colors.teal' }));
    expect(root).toHaveClass('dark');
    expect(root).toHaveAttribute('data-accent', 'teal');

    view.unmount();
    root.className = '';
    root.removeAttribute('data-accent');
    firstPaint();
    expect(root).toHaveAttribute('data-accent', 'teal');
    app(<LookSettings />);
    expect(root).toHaveClass('dark');
    expect(screen.getByRole('radio', { name: 'modes.dark' })).toBeChecked();
    expect(screen.getByRole('radio', { name: 'colors.teal' })).toBeChecked();
  });

  it('follows an accent chosen in another tab', async () => {
    firstPaint();
    app(<LookSettings />);
    localStorage.setItem(ACCENT_STORAGE_KEY, 'green');
    act(() => {
      window.dispatchEvent(new StorageEvent('storage', { key: ACCENT_STORAGE_KEY }));
    });
    expect(root).toHaveAttribute('data-accent', 'green');
    await waitFor(() => expect(screen.getByRole('radio', { name: 'colors.green' })).toBeChecked());
  });

  it('takes an accent stored after the head script ran', () => {
    firstPaint();
    localStorage.setItem(ACCENT_STORAGE_KEY, 'violet');
    app(<LookSettings />);
    expect(root).toHaveAttribute('data-accent', 'violet');
  });

  it('shows the accent in use after leaving and coming back with storage blocked', () => {
    const blocked = () => {
      throw new Error('blocked');
    };
    vi.stubGlobal('localStorage', { getItem: blocked, setItem: blocked });
    firstPaint();
    const view = app(<LookSettings />);
    fireEvent.click(screen.getByRole('radio', { name: 'colors.blue' }));
    const page = (children: React.ReactNode) => (
      <ThemeProvider attribute="class" defaultTheme="system" enableSystem>
        {children}
      </ThemeProvider>
    );
    view.rerender(page(null));
    view.rerender(page(<LookSettings />));
    expect(screen.getByRole('radio', { name: 'colors.blue' })).toBeChecked();
  });

  it('falls back to orange for an accent it does not know', () => {
    localStorage.setItem(ACCENT_STORAGE_KEY, 'plaid');
    firstPaint();
    expect(root).toHaveAttribute('data-accent', 'orange');
    app(<LookSettings />);
    expect(screen.getByRole('radio', { name: 'colors.orange' })).toBeChecked();
  });

  it('still works when storage throws', () => {
    const blocked = () => {
      throw new Error('blocked');
    };
    vi.stubGlobal('localStorage', { getItem: blocked, setItem: blocked });
    firstPaint();
    expect(root).toHaveAttribute('data-accent', 'orange');
    app(<LookSettings />);
    fireEvent.click(screen.getByRole('radio', { name: 'colors.blue' }));
    fireEvent.click(screen.getByRole('radio', { name: 'modes.dark' }));
    expect(root).toHaveAttribute('data-accent', 'blue');
    expect(root).toHaveClass('dark');
  });
});

it('keeps the chosen color on browser bar tags that are rendered again', async () => {
  localStorage.setItem('theme', 'dark');
  const tag = () => {
    const meta = document.createElement('meta');
    meta.name = 'theme-color';
    meta.content = LOOK_BACKGROUNDS.light;
    return meta;
  };
  const first = tag();
  document.head.append(first);
  app(null);
  await waitFor(() => expect(first.content).toBe(LOOK_BACKGROUNDS.dark));

  const replacement = tag();
  first.replaceWith(replacement);
  await waitFor(() => expect(replacement.content).toBe(LOOK_BACKGROUNDS.dark));
  replacement.content = LOOK_BACKGROUNDS.light;
  await waitFor(() => expect(replacement.content).toBe(LOOK_BACKGROUNDS.dark));
  replacement.remove();
});

it('steps the header button through light, dark and system', () => {
  localStorage.setItem('theme', 'light');
  app(<Header />);
  const press = () => fireEvent.click(screen.getByRole('button', { name: 'theme' }));
  const seen = [localStorage.getItem('theme')];
  for (let presses = 0; presses < 3; presses += 1) {
    press();
    seen.push(localStorage.getItem('theme'));
  }
  expect(seen).toEqual(['light', 'dark', 'system', 'light']);
});

it('sets titles and actions in the title font', async () => {
  const config = { ...require('../tailwind.config.js'), content: [{ raw: 'h1 button' }] };
  const output = await postcss([tailwindcss(config)]).process(readFileSync('app/globals.css', 'utf8'), { from: undefined });
  expect(output.css).toMatch(/h1, h2, h3, button:not\(\[role\]\) \{\s*font-family: Archivo,/);
});

it('puts the new color classes in Tailwind output', async () => {
  const names = ['success', 'warning', 'information', 'danger', 'highlight'];
  const classes = [...names.map((name) => `bg-${name}`), 'text-highlight-foreground', 'bg-highlight-soft', 'bg-plate', 'bg-primary/50', 'font-title'];
  const config = { ...require('../tailwind.config.js'), content: [{ raw: classes.join(' ') }] };
  const output = await postcss([tailwindcss(config)]).process('@tailwind utilities;', { from: undefined });
  for (const name of names) expect(output.css).toContain(`.bg-${name} {`);
  expect(output.css).toContain('.text-highlight-foreground {');
  expect(output.css).toContain('.bg-highlight-soft {');
  expect(output.css).toContain('.bg-plate {');
  expect(output.css).toContain('hsl(var(--primary) / 0.5)');
  expect(output.css).toContain('Archivo');
});
