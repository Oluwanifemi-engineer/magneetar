import { readdirSync, readFileSync, statSync } from 'fs';
import { join, extname, resolve } from 'path';
import { ICON_SIZES } from '@/lib/tokens';

/**
 * Legibility guard.
 *
 * Two rules this codebase violated in ways no render test caught:
 *
 *  1. Text is never translucent. Expressing a text hierarchy as alpha on top of
 *     an already-muted token put foregrounds below WCAG AA at the glyph —
 *     `text-mag-text-muted/60` measured 3.39:1 and `text-emerald-500/50` 2.66:1
 *     against the real surfaces. Tint belongs on the container's background and
 *     border, which are already tinted; the glyph stays a full-opacity token.
 *
 *  2. Nothing renders below 11px on screen. An 8px badge label is unreadable at
 *     any contrast. The single exception is SVG text, where `text-[7px]` is a
 *     viewBox unit that scales with its graphic, not a pixel size.
 *
 * Measured values live in tailwind.config.ts (the mag text scale) — every tier
 * there clears 4.5:1 against mag.bg, mag.surface and mag.surface-raised.
 */

const SRC_ROOT = resolve('src');
const EXTENSIONS = ['.ts', '.tsx', '.css'];

const UI_FLOOR_PX = 11;

/** SVG viewBox units that scale with their graphic rather than the viewport. */
const SIZE_ALLOWLIST: Array<{ file: string; token: string; why: string }> = [
  {
    file: 'src/components/landing/Hero.tsx',
    token: 'text-[7px]',
    why: 'inside an SVG viewBox — user units, scaled with the gauge, not screen px',
  },
];

/**
 * Alpha on a foreground is allowed only where the value still clears AA.
 * white/70 measures 9.77:1 on mag.bg; the /10 is a deliberately decorative
 * watermark (a step number repeated as texture, aria-level decoration).
 */
const ALPHA_TEXT_ALLOWLIST = ['text-white/70', 'text-white/85', 'text-mag-text-muted/10'];

/**
 * Illstrations, not UI icons. A hero mark rendered at 64px reads better with a
 * thin stroke, so it may set its own — but the exception is named here with a
 * reason rather than left implicit, and UI icons get no such licence.
 */
const STROKE_ALLOWLIST: Array<{ file: string; why: string }> = [
  {
    file: 'src/components/landing/Security.tsx',
    why: 'hero shield illustration at 64px — a default 2px stroke reads as a blob at that size',
  },
];

function walk(dir: string, out: string[] = []): string[] {
  for (const entry of readdirSync(dir)) {
    // These rules govern rendered UI. Test source is never shipped, and this
    // file necessarily quotes the very tokens it forbids.
    if (entry === '__tests__') continue;
    const full = join(dir, entry);
    if (statSync(full).isDirectory()) walk(full, out);
    else if (EXTENSIONS.includes(extname(entry))) out.push(full);
  }
  return out;
}

const FILES = walk(SRC_ROOT).map((f) => ({
  path: f,
  rel: f.replace(resolve('.') + '/', ''),
  text: readFileSync(f, 'utf8'),
}));

describe('Legibility floor', () => {
  it('renders no text below 11px (except SVG viewBox units)', () => {
    const offenders: string[] = [];

    for (const { rel, text } of FILES) {
      const lines = text.split('\n');
      lines.forEach((line, i) => {
        for (const match of line.matchAll(/\btext-\[(\d+(?:\.\d+)?)px\]/g)) {
          const token = match[0];
          const px = parseFloat(match[1]);
          if (px >= UI_FLOOR_PX) continue;
          const allowed = SIZE_ALLOWLIST.some((a) => a.file === rel && a.token === token);
          if (!allowed) offenders.push(`${rel}:${i + 1} ${token} — "${line.trim().slice(0, 90)}"`);
        }
      });
    }

    if (offenders.length) {
      throw new Error(
        `Text below the ${UI_FLOOR_PX}px legibility floor:\n${offenders.join('\n')}\n\n` +
          'Use the mag text scale (text-[11px] / text-xs and up). If this is SVG text ' +
          'whose size is in viewBox units, add it to SIZE_ALLOWLIST with a reason.',
      );
    }
  });

  it('never expresses text colour as alpha on a muted token', () => {
    const offenders: string[] = [];

    for (const { rel, text } of FILES) {
      const lines = text.split('\n');
      lines.forEach((line, i) => {
        // Match the colour utility itself, with any variant prefix (placeholder:,
        // hover:, focus:, group-hover:, even inside a template literal).
        for (const match of line.matchAll(/(?:[a-z-]+:)*text-[a-z0-9-]+\/\d+/g)) {
          const token = match[0];
          if (ALPHA_TEXT_ALLOWLIST.includes(token)) continue;
          offenders.push(`${rel}:${i + 1} ${token} — "${line.trim().slice(0, 90)}"`);
        }
      });
    }

    if (offenders.length) {
      throw new Error(
        `Translucent text colour found:\n${offenders.join('\n')}\n\n` +
          'Alpha on a foreground is what dropped contrast below AA. Use a full-opacity ' +
          'token (text-mag-text / -dim / -muted, text-emerald-400, text-red-400, ...) and ' +
          'put the subtlety on the container background/border instead. See the text scale ' +
          'in tailwind.config.ts for verified ratios.',
      );
    }
  });

  it('draws every icon on the size scale', () => {
    const scale = ICON_SIZES as readonly number[];
    const offenders: string[] = [];

    for (const { rel, text } of FILES) {
      const lines = text.split('\n');
      lines.forEach((line, i) => {
        for (const match of line.matchAll(/\bsize=\{(\d+)\}/g)) {
          const px = parseInt(match[1], 10);
          if (!scale.includes(px)) {
            offenders.push(`${rel}:${i + 1} size={${px}} — \"${line.trim().slice(0, 80)}\"`);
          }
        }
      });
    }

    if (offenders.length) {
      throw new Error(
        `Icon size off the scale (${scale.join(', ')}):\n${offenders.join('\n')}\n\n` +
          'Use a step from RHYTHM/ICON_SIZES in src/lib/tokens.ts. Ad-hoc sizes are ' +
          'what made two same-kind icons look different on the same screen.',
      );
    }
  });

  it('does not override the lucide stroke weight, and uses one icon library', () => {
    const offenders: string[] = [];
    const SECOND_ICON_LIBRARIES = [
      '@heroicons',
      'react-icons',
      '@radix-ui/react-icons',
      'phosphor-react',
    ];

    for (const { rel, text } of FILES) {
      const lines = text.split('\n');
      lines.forEach((line, i) => {
        // A stroke override means this icon renders at a different weight than
        // every other icon on the page.
        const strokeAllowed = STROKE_ALLOWLIST.some((a) => a.file === rel);
        if (/strokeWidth=\{/.test(line) && !strokeAllowed) {
          offenders.push(`${rel}:${i + 1} strokeWidth override — "${line.trim().slice(0, 80)}"`);
        }
        for (const lib of SECOND_ICON_LIBRARIES) {
          if (line.includes(`from '${lib}`))
            offenders.push(`${rel}:${i + 1} second icon library: ${lib}`);
        }
      });
    }

    if (offenders.length) {
      throw new Error(
        `Icon rendering drift:\n${offenders.join('\n')}\n\n` +
          'lucide-react at its default stroke (2) is the single icon source; ' +
          'bespoke illustrations may set strokeWidth as an SVG attribute on their own paths.',
      );
    }
  });

  it('does not use a status colour as a focus indicator', () => {
    // Focus states belong to the brand accent, like every other interactive state.
    const offenders: string[] = [];

    for (const { rel, text } of FILES) {
      const lines = text.split('\n');
      lines.forEach((line, i) => {
        for (const match of line.matchAll(
          /focus:(?:border|ring)-(emerald|amber)-[0-9]+(?:\/\d+)?/g,
        )) {
          offenders.push(`${rel}:${i + 1} ${match[0]}`);
        }
      });
    }

    if (offenders.length) {
      throw new Error(
        `Status colour used as a focus indicator:\n${offenders.join('\n')}\n\n` +
          'Use focus:border-mag-primary-bright / focus:ring-mag-primary-bright — the ' +
          'brand accent owns focus, and at full opacity it clears 3:1 against every surface.',
      );
    }
  });

  it('does not use a status colour as a primary control', () => {
    // The token contract reserves the brand accent for primary actions; emerald
    // is status only. White on emerald-500 measures 2.54:1 either way.
    const offenders: string[] = [];

    for (const { rel, text } of FILES) {
      const lines = text.split('\n');
      lines.forEach((line, i) => {
        if (!/bg-emerald-(400|500|600)\b/.test(line)) return;
        if (!/text-white/.test(line)) return;
        offenders.push(`${rel}:${i + 1} — "${line.trim().slice(0, 110)}"`);
      });
    }

    if (offenders.length) {
      throw new Error(
        `Status colour used as a primary control (white on emerald = 2.54:1):\n${offenders.join('\n')}\n\n` +
          'Primary controls use bg-mag-primary with hover:bg-mag-primary-dim.',
      );
    }
  });
});
