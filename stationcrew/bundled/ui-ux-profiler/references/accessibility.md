# Accessibility checks

Based on WCAG 2.2 and the WAI-ARIA Authoring Practices Guide (APG), checked 2026-12-28 (see `sources.md`). **Report what you tested and how. Never claim WCAG conformance from an audit like this** — say "no failures found in the inspected screens for X", with the evidence.

## Quick audit checklist

| Check | How to verify | WCAG |
|---|---|---|
| Every control has an accessible name; icon-only buttons included | Accessibility tree / devtools, or a screen reader | 1.1.1, 4.1.2 |
| Visible label text is contained in the accessible name | Compare label and computed name | 2.5.3 |
| All functions work by keyboard; no traps | Tab through every inspected screen | 2.1.1, 2.1.2 |
| Focus order makes sense; focus always visible; not hidden under sticky headers | Keyboard walk-through, screenshots | 2.4.3, 2.4.7, 2.4.11 |
| Text contrast ≥ 4.5:1 (large-scale text ≥ 3:1) | Measure sampled colors | 1.4.3 |
| Icons, control borders and state indicators ≥ 3:1 against adjacent colors | Measure | 1.4.11 |
| Color is not the only signal | Inspect states, errors, charts | 1.4.1 |
| Pointer targets ≥ 24×24 CSS px, or spaced per the exception | Measure bounding boxes | 2.5.8 |
| Reflow at 320 CSS px width without 2D scrolling | Resize the viewport | 1.4.10 |
| Text resizes to 200% without loss | Zoom | 1.4.4 |
| Tooltips/hover content: dismissible (Esc), hoverable, persistent | Hover and focus each | 1.4.13 |
| Status messages announced without moving focus (`role="status"`/`alert`) | Inspect markup, screen reader | 4.1.3 |
| Errors identified in text, with a suggestion | Trigger validation | 3.3.1, 3.3.3 |
| Inputs have labels or instructions | Inspect forms | 3.3.2 |
| Same function, same icon and label across screens | Compare screens | 3.2.4 |

## WCAG 2.2 criteria most relevant to UI audits

| SC | Name | Level | Requirement |
|---|---|---|---|
| 1.1.1 | Non-text Content | A | Non-text content has a text alternative; a control has a name that describes its purpose; decoration can be ignored by assistive technology. |
| 1.3.1 | Info and Relationships | A | Structure conveyed visually is programmatically determinable. |
| 1.4.1 | Use of Color | A | Color is not the only means of conveying information or state. |
| 1.4.3 | Contrast (Minimum) | AA | 4.5:1 for text; 3:1 for large-scale text (at least 18pt, or 14pt bold). |
| 1.4.4 | Resize Text | AA | Text resizes to 200% without loss of content or function. |
| 1.4.10 | Reflow | AA | No 2D scrolling at 320 CSS px width (vertical content) or 256 CSS px height (horizontal). |
| 1.4.11 | Non-text Contrast | AA | 3:1 for UI component boundaries, states and meaningful graphics, including icons. |
| 1.4.12 | Text Spacing | AA | No loss with line height 1.5×, paragraph spacing 2×, letter spacing 0.12×, word spacing 0.16×. |
| 1.4.13 | Content on Hover or Focus | AA | Dismissible, hoverable, persistent. |
| 2.1.1 | Keyboard | A | All functionality operable by keyboard. |
| 2.1.2 | No Keyboard Trap | A | Focus can always move away by keyboard. |
| 2.4.3 | Focus Order | A | Order preserves meaning and operability. |
| 2.4.6 | Headings and Labels | AA | Headings and labels describe topic or purpose. |
| 2.4.7 | Focus Visible | AA | A visible focus indicator. |
| 2.4.11 | Focus Not Obscured (Minimum) | AA | The focused component is not entirely hidden by author content. |
| 2.4.13 | Focus Appearance | AAA | Indicator at least a 2 CSS px perimeter with 3:1 change in contrast. |
| 2.5.3 | Label in Name | A | Accessible name contains the visible label text. |
| 2.5.8 | Target Size (Minimum) | AA | 24×24 CSS px, with spacing, equivalent, inline, user-agent and essential exceptions. |
| 3.2.1 / 3.2.2 | On Focus / On Input | A | Focus or input doesn't unexpectedly change context. |
| 3.2.3 | Consistent Navigation | AA | Repeated navigation in the same relative order. |
| 3.2.4 | Consistent Identification | AA | Same function identified consistently. |
| 3.2.6 | Consistent Help | A | Help mechanisms in the same relative order. |
| 3.3.1 | Error Identification | A | Errors identified and described in text. |
| 3.3.2 | Labels or Instructions | A | Provided when input is needed. |
| 3.3.3 | Error Suggestion | AA | Correction suggestions offered when known. |
| 3.3.4 | Error Prevention (Legal, Financial, Data) | AA | Reversible, checked, or confirmable. |
| 3.3.7 | Redundant Entry | A | Don't make users re-enter information in the same process. |
| 3.3.8 | Accessible Authentication (Minimum) | AA | No cognitive function test without an alternative or assistance (e.g. paste, password managers). |
| 4.1.2 | Name, Role, Value | A | Name, role, states and values programmatically available. |
| 4.1.3 | Status Messages | AA | Status messages exposed via role/properties without moving focus. |

**4.1.1 Parsing is obsolete in WCAG 2.2** ("no longer has utility and is removed"). Don't report findings against it.

Large text in CSS pixels: commonly cited as about 24px regular / 18.66px bold — **[UNVERIFIED]**; the spec only gives points.

## Accessible names for icon-only buttons (APG)

- Prefer visible text and native HTML naming. Use `aria-label` on the button when there is no visible text.
- `aria-labelledby` has the highest precedence and can reference hidden content.
- Name the function, not the shape: an X icon is "Close". One to three words. Don't include the role ("Close button").
- `title` is only a fallback name; it is not discoverable and not accessible to everyone. Don't rely on it as the tooltip.
- A tooltip (`role="tooltip"`, linked by `aria-describedby`) is a **description, not the name**. The button still needs its own name. (In MUI, the Tooltip labels its child by default — see `components.md`.)
- Icon libraries hide icons by default (Lucide v1 sets `aria-hidden="true"`; Material Icons and Carbon icons are decorative by default), so the name must be on the button. Lucide's docs say visually hidden text inside the button is usually more reliable than `aria-label`. (The APG page itself does not describe a visually-hidden CSS technique — **[UNVERIFIED]** there.)

## APG keyboard patterns

**Button** — Enter and Space activate. Toggle buttons use `aria-pressed`, and their label does not change with state (if the label changes, e.g. Mute→Unmute, drop `aria-pressed`). Unavailable: `aria-disabled="true"`.

**Menu button** — trigger has `aria-haspopup="menu"` and `aria-expanded`. Enter/Space (and optionally Down Arrow) open the menu and focus the first item; Up Arrow (optional) focuses the last.

**Menu / menubar** — Up/Down move within a menu; Left/Right move in a menubar or open/close submenus; Home/End; type-ahead optional; Escape closes and returns focus to the trigger; Tab leaves the menu. Items: `menuitem`, `menuitemcheckbox`, `menuitemradio` (with `aria-checked`). Disabled items stay focusable.

**Toolbar** — `role="toolbar"` with a label, for groups of **three or more** controls. One tab stop; arrow keys move between controls (roving `tabindex`: current `0`, others `-1`), Home/End optional. Avoid controls that need arrow keys; if unavoidable, put only one, last. Focus indicator always visible and distinct from the selected state. Shortcuts are not a substitute for keyboard navigation.

**Tabs** — `tablist` (labeled) > `tab` (`aria-selected`, `aria-controls`) and `tabpanel` (`aria-labelledby`). Left/Right (Up/Down if vertical) move between tabs and wrap; Home/End optional; Tab moves into the panel. Automatic activation only when panels appear without noticeable delay; otherwise manual (Enter/Space).

**Dialog (modal)** — `role="dialog"`, `aria-modal="true"`, labeled by its title. Tab cycles inside; Escape closes. Focus the first focusable element on open (for destructive confirmations, the least destructive action); return focus to the trigger on close.

**Disclosure** — a button with `aria-expanded`; Enter/Space toggles.

**Tooltip** — the APG Tooltip pattern is **still a draft** ("work in progress; it does not yet have task force consensus"). Its current guidance: `role="tooltip"`, referenced by `aria-describedby`; Escape dismisses; focus stays on the trigger; hover tooltips stay open while the pointer is over the trigger or the tooltip (consistent with WCAG 1.4.13). Treat WCAG 1.4.13 as the requirement and the APG as guidance.

**Combobox** — `role="combobox"` with `aria-controls` to a `listbox`, `aria-expanded`, `aria-activedescendant`, `aria-autocomplete`. Down Arrow opens and moves into the popup; Enter accepts; Escape closes (or clears); Tab leaves (the popup is not in the tab order).

**Listbox** — `listbox` (labeled) > `option`. Up/Down move; type-ahead; for multi-select, Space toggles and Shift+arrows extend. Use `aria-selected` or `aria-checked`, not both.

## Evidence wording

- Good: "Tabbed through Dashboard and Settings at 1280px: all 23 controls reachable, focus visible; 2 icon buttons in the table toolbar have no accessible name (`src/components/Toolbar.tsx:41`, `:58`)."
- Not acceptable: "The app is WCAG AA compliant." / "Accessibility looks fine." without tests.
- If a check needs a tool you don't have (screen reader, contrast measurement), mark it unchecked and, if needed, rate Accessibility `unknown`.
