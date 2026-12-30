# Components, icons and labels

Facts below were checked against live docs on 2026-12-28 (see `sources.md`). Items marked **[UNVERIFIED]** could not be confirmed; treat them as hints, not facts. Items marked **[GUIDANCE]** are recommendations drawn from the docs, not something a doc states.

## Icons vs labels (NN/g, Carbon)

The goal is less text, not "replace every word with an icon".

- **Few icons are universal.** Only home, print and search (magnifying glass) come close; the hamburger is getting there. Heart and star are often misread. (NN/g, Icon Usability)
- **NN/g's default is icon + visible label.** Hover-only labels add interaction cost and fail on touch. If you can't think of a fitting icon within about 5 seconds, use text. (NN/g)
- **One icon per function**, used the same way everywhere. (NN/g; WCAG 3.2.4)
- **Icon-only buttons should be used sparingly**: when the icon is standard and recognizable without a label, or when space is tight and a toolbar of icon buttons is needed. A tooltip is always required. (Carbon)
- **Danger actions should not be icon-only.** Use a visible label. (Carbon)
- **Tooltips**: one- or two-word description of the button's function; succinct; never essential task instructions (tooltips are not persistent); no interactive content (use a toggletip/disclosure instead). Tooltips don't work on touchscreens. (Carbon, NN/g)

**[GUIDANCE] Decision rule:**
1. Primary and navigation actions: icon + visible label (or label only).
2. Frequent, recognizable actions in a dense toolbar (search, edit, download, filter, settings, zoom, expand, close): icon-only + accessible name + tooltip.
3. Destructive or ambiguous actions: always a visible label.
4. Anything a user must know to complete the task: visible on the page, not in a tooltip.

## Toolbars, menus and tabs

- **One primary button per screen** (Carbon allows two only temporarily). Secondary buttons not in isolation; ghost for the least pronounced actions; danger style for destructive ones. Don't mix button sizes in a group. (Carbon)
- **Table toolbar**: global table actions only (search, filters, display settings); row actions don't belong there. Up to **five** actions; more go into an overflow menu. Toolbar height matches the table row height (Carbon densities 24/32/40/48/64px). (Carbon data table)
- **Overflow menu**: use it for extra options under space constraints, typically in rows and cards. With more than three interactive icons, move less important ones into it. If an overflow menu would hold fewer than three options, keep them inline as icon buttons. (Carbon)
- **Menu button**: all actions equally important, often in a page header. **Combo/split button**: one dominant action plus related variants. (Carbon)
- **[UNVERIFIED]** Where a delete item goes in a Carbon overflow menu (commonly last, after a divider) and a maximum item count — the overflow-menu page returned 404.
- **Tabs** switch views; tab labels are either all icons or all text, not mixed. (MUI)
- **Toggle groups** change a setting in place (exclusive like view mode, or multiple like bold/italic). (MUI ToggleButtonGroup, shadcn Toggle Group)
- **Speed dial**: three to six actions; more than six needs something other than a FAB. (MUI)

**[GUIDANCE] Menu choice:**
- Dropdown/overflow menu — secondary actions on a row, card or toolbar.
- Context menu — right-click accelerators that **duplicate** visible actions; never the only path (it's invisible and awkward on touch).
- Menubar — desktop-style apps.
- Command palette (shadcn Command) — searchable actions for experts.
- Split/combo button — one dominant action plus variants.

## Spacing and type (Carbon, as a reference scale)

- Spacing scale in multiples of 2/4/8: 2, 4, 8, 12, 16, 24, 32, 40, 48, 64, 80, 96, 160 px. Avoid off-scale values.
- Productive type set (dense product UI): 14px base. Expressive set (content pages): 16px base.
- Prefer the app's own tokens; use these only when the app has none.

## Detecting the stack (do this first)

**[GUIDANCE]**
- `components.json` present → shadcn/ui. Use its `iconLibrary` setting.
- `@mui/material` present → MUI with `@mui/icons-material`.
- `@carbon/react` present → Carbon with `@carbon/icons-react`.
- None → use what's there; Lucide is a neutral default if icons are missing entirely.
- **One component library and one icon family per product.** Mixed icon sets break stroke weight, grid and corner radius (Lucide: 24px, 2px stroke; Carbon: 16px-first; Material Filled: solid). In MUI also pick one icon theme. If a second set is unavoidable (e.g. brand logos), confine it to one area.
- No new dependency without a clear benefit you can state.

## shadcn/ui

- Not a component library in the usual sense: component code is added to your project and is open for modification, distributed through a schema and a CLI (`npx shadcn@latest add <component>`, or the pnpm/dlx equivalent).
- **Primitives: new projects default to Base UI.** Radix is still fully supported and not deprecated (`shadcn init -b radix`). React Aria is a third first-class base (`init --base aria`). Component docs have per-base pages. Do not assume Radix; check the existing components.
- Relevant components: Button, Button Group, Dropdown Menu, Context Menu, Menubar, Tabs, Tooltip, Toggle, Toggle Group, Command, Popover, Sheet, Dialog, Drawer, Navigation Menu, Sidebar, Kbd, Empty, Spinner, Skeleton, Toast.
- **Button sizes**: `default`, `xs`, `sm`, `lg`, `icon`, `icon-xs`, `icon-sm`, `icon-lg`. **Variants**: `default`, `outline`, `ghost`, `destructive`, `secondary`, `link`.
- Tooltip: `Tooltip` > `TooltipTrigger` + `TooltipContent`, with `TooltipProvider` at the app root. To show a tooltip on a disabled button, wrap it in a span.
- Icons: Lucide is the default icon set; `components.json` has an `iconLibrary` string. **[UNVERIFIED]** its default value and the list of other supported libraries.
- Styles include compact ones (Nova: reduced padding; Mira: for dense interfaces). `style` cannot be changed after init.
- The button docs give no prose guidance on `aria-label` for icon-only buttons — add it yourself.

## MUI

- **IconButton**: put `aria-label` on the button (MUI icons docs). `size` and `color` props; `loading` prop since v6.4.0.
- **Tooltip**: by default it labels its child; `describeChild` makes it a description instead (don't use that when the tooltip is the only visual label). Disabled elements need a wrapper (e.g. a span). Interactive by default; `disableInteractive` means not meeting WCAG 1.4.13. `enterTouchDelay` defaults to 700ms.
- **Menu**: includes a context-menu demo, dense menus, checkbox/radio items (`menuitemcheckbox`/`menuitemradio`, `aria-checked`).
- **Tabs**: icon tabs (`iconPosition` start/end/bottom, default top), scrollable and vertical variants; manual activation by default, `selectionFollowsFocus` for automatic. Label the tab list.
- **ToggleButtonGroup**: `role="group"`; each ToggleButton sets `aria-pressed`; label each button with `aria-label`.
- **App Bar / Toolbar**: `<Toolbar variant="dense">` for desktop density.
- **Breakpoints**: xs 0, sm 600, md 900, lg 1200, xl 1536 px.

## Material Icons (`@mui/icons-material`)

- Depends on `@mui/material` and Emotion; 2,100+ icons as `SvgIcon` components.
- Themes: Filled (default), Outlined, Rounded, Two-tone, Sharp — append the theme to the name (`DeleteOutlined`). Pick one.
- Decorative by default (`aria-hidden` added). A meaningful standalone icon uses `titleAccess`. For icon buttons, name the button.
- Prefer path imports (`@mui/icons-material/Delete`) for bundle size.

## Lucide

- 2000+ open-source SVG icons on a 24×24 grid with 2px strokes, round caps and joins.
- **v1 package names**: `lucide-react`, `@lucide/vue` (renamed from `lucide-vue-next`), `@lucide/svelte`, `@lucide/angular` (standalone), `@lucide/astro`, `@lucide/solid` (Solid 2), `lucide-solid`, `lucide-preact`, `lucide-react-native`, `lucide` (vanilla), `lucide-static`. v1 removed brand icons (use Simple Icons for logos) and the UMD build.
- **[UNVERIFIED]** whether the legacy packages (`lucide-vue-next`, `lucide-svelte`, `lucide-angular`) still receive updates — prefer the v1 names for new work.
- lucide-react defaults: `size` 24, `color` currentColor, `strokeWidth` 2, `nonScalingStroke` false. **[UNVERIFIED]** whether `nonScalingStroke` replaced `absoluteStrokeWidth`.
- **Accessibility: icons are `aria-hidden="true"` by default.** For icon-only buttons, put the name on the button (or in visually hidden text inside the button), not on the icon. Omit `aria-label` on decorative icons.
- Naming: icon names are kebab-case and describe what the icon shows. React components are PascalCase (`Camera`); prefixed/suffixed aliases (`LucideHome`, `HomeIcon`) avoid name collisions.

## Carbon icons (`@carbon/icons-react`)

- Sizes 16, 20, 24, 32 (default 16). Decorative by default (`aria-hidden`) unless given `aria-label`/`aria-labelledby`.
- Center-align icons with text, match icon color to text color, keep icon size consistent, same 4.5:1 contrast as text.
- Carbon asks for touch targets of 44px or larger for interactive icons (stricter than WCAG 2.5.8's 24px minimum).
