/**
 * Prettier configuration for the Magneetar dashboard.
 *
 * Why these values, and not the defaults: adopting a formatter means
 * reformatting the code that already exists, so each choice was measured
 * against this codebase before being made. Churn over `dashboard/src`
 * (files / changed lines) with the settings below:
 *
 *   printWidth  80  →  127 files / 13,807 lines
 *   printWidth 100  →  122 files / 10,210 lines   ← chosen
 *   printWidth 120  →  119 files /  8,904 lines
 *
 * 80 is prettier's default but buys nothing here for 3,600 extra changed
 * lines; 120 saves only ~1,300 lines over 100 while making lines harder to
 * read. 100 is the usual middle ground and the closest to how the code was
 * already written.
 *
 * Every field is set explicitly rather than left to prettier's own defaults,
 * so a future major cannot silently reformat the tree when its defaults move
 * (that is exactly how `trailingComma` changed between prettier 2 and 3).
 */
module.exports = {
  printWidth: 100,
  tabWidth: 2,
  useTabs: false,

  semi: true,
  singleQuote: true,
  // `singleQuote` governs JS string literals only; JSX attributes stay
  // double-quoted (`className="..."`), as the codebase already writes them.
  jsxSingleQuote: false,

  // "all" is prettier 3's default and the reason trailing commas exist: adding
  // a last element changes one line instead of two. Against "es5" it costs
  // 7 files / 132 lines of one-off churn — noise, for cleaner diffs forever.
  trailingComma: 'all',

  arrowParens: 'always',
  bracketSpacing: true,
  bracketSameLine: false,

  // The repo runs a mixed-line-ending pre-commit hook. Be explicit so the
  // formatter cannot fight it.
  endOfLine: 'lf',
};
