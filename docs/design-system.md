# Design system

How the web app (`web/src`) looks, and which value to use where. The values live in one place, `web/src/styles/tokens.css`; shared classes live in `web/src/styles/components.css`. Read this before adding or restyling UI.

## Rules

1. Use a token. If a value isn't on a scale, take the nearest step.
2. Use a shared class or component before writing a new one.
3. A real exception stays next to a one-line comment that says why.
4. Name colours by role in component CSS, never by hex.
5. There is no dark mode.

## Colour

| Token | Use |
|---|---|
| `--color-background` | The page |
| `--color-surface`, `--color-surface-hover` | Sheets, fields and text on filled buttons; the fill under a hovered control |
| `--color-text`, `--color-text-muted`, `--color-placeholder` | Main text; supporting text; field placeholders |
| `--color-border`, `--color-border-strong` | Decorative hairlines; edges of fields |
| `--color-primary`, `--color-primary-hover` | Filled buttons, outlined buttons' edges, chosen options, the ink band |
| `--color-accent` | Focus rings, current-page marks, melody notes, progress. Not for text: it misses 4.5:1 |
| `--color-accent-text`, `--color-accent-wash` | Brass text; the drop target and the bar being played |
| `--color-accent-inverse`, `--color-text-muted-inverse` | Brass and muted text on the ink band |
| `--color-success`, `--color-warning`, `--color-danger` | Status. Always with a word, never colour alone |

Text needs 4.5:1 contrast, and field edges, focus rings and marks need 3:1. The measured pairs are listed at the top of `tokens.css`; update them when a colour changes.

## Type

Headings, song names and dialog questions use `--serif`; everything else uses `--sans`.

| Size | Weight | Line height | Use |
|---|---|---|---|
| `--step--1` 14px | 400, 500 for errors and quiet buttons, 600 for labels | body | Hints, details, compact buttons |
| `--step-0` 17px | 400, 600 for buttons and h3 | body, h3 snug | Body, fields, buttons |
| `--step-1` 20px | 400, 500 for song names | snug, intro text body | Intro text, song names, dialog questions |
| `--step-2` 26px | 500, 600 for page titles | snug, page titles tight | Section titles; page titles on phones |
| `--step-3` 36px | 600 | tight | Page titles |
| `--step-display` 44-80px | 600 | tight | The landing title only |

Digits that change in place, such as a time, use `font-variant-numeric: tabular-nums`; buttons already have it.

Line heights are `--leading-tight` (1.1), `--leading-snug` (1.3) and `--leading-body` (1.5).

## Spacing

`--space-1` to `--space-8`: 4, 8, 12, 16, 24, 32, 48, 72px.

- Inside a component: 1 to 4. A sheet's or notice's own padding is 5 or `--inset-sheet`.
- Between elements: 4 to 6.
- Between sections: 7 and 8.
- `--page-margin` (20px) is the page's side margin and nothing else.

Spacing that must grow with its text, such as a status dot's gap, uses `em`.

## Sizes and shape

- **Controls:** `--control-height` (44px), or `.compact` at 36px, which grows to 44px on touch screens.
- **Icons:** add `.icon` (16px, 1.5 stroke); `.icon-solid` fills it instead.
- **Corners:** `--radius-control` for controls and `--radius-box` for boxes with only text by their edges. A box that holds controls is a `.sheet`: set its padding through `--inset` and the corner follows. `--radius-inner` is for a fill inside a control, `--inset-control` from its edge.
- **Shadows:** `--shadow-sheet` for sheets, `--shadow-raised` for dialogs. Notices are flat.
- **Not tokens:** widths and heights that belong to one layout (a column, the drop zone, the Play button), 1px and 2px lines, and measurements inside a drawing.
- **Breakpoints:** 40rem (phones), 48rem and 60rem. CSS can't read a token in a media query, so write these out.

## Motion

| Token | Use |
|---|---|
| `--duration-fast` 150ms | Hover, press and focus |
| `--duration` 250ms | Something appears or moves |
| `--duration-slow` 400ms | The Arrange a new song button and the form it opens; a played note fading |
| `--ease-out` | The default |
| `--ease-move` | Something that slides or turns from one place to another |

Loops only show that work is going on, and keep their own timing next to their keyframes. The upload bar is linear because it tracks real progress. `base.css` turns every animation and transition off for people who ask for reduced motion, so a state must also make sense without them. Scrolling done in TypeScript has to check that setting itself.

## Shared pieces

| Need | Use |
|---|---|
| Button | `.primary` leads, `.secondary` supports, `.quiet` sits back; add `.compact`, `.danger` or `.lead` |
| Button that reads as a link | `.link-button` |
| Field | `.field`, `.field-label`, `.text-input`, then `.hint` or `.error` |
| Card or panel | `.sheet` |
| Loading, empty or error message | `.notice`, with `.danger` for errors |
| Modal question | `ConfirmDialog` |
| Level choice | `LevelPicker` |
| Song status | `StatusBadge` |
| Download buttons | `Downloads` |
| Drawn staff | `.staff`, coloured through `--staff-ink`, `--staff-lines` and `--staff-melody` |

Every control needs hover, focus and disabled states, and a busy one if it waits for the server. The focus ring is `--focus-ring` at a 2px offset, and comes for free from `base.css`.
