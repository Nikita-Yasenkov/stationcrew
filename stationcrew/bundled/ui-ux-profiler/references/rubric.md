# Scoring rubric

100 points across eight categories. Rate each category **0–4** against the criteria below, or `unknown` if you could not verify it. Rate only from evidence you gathered (screens, interactions, code, tool output). When a category falls between two levels, pick the lower one and say why.

| Key (for `score_ui.py`) | Category | Weight |
|---|---|---|
| `task_completion` | Task completion | 20 |
| `accessibility` | Accessibility | 20 |
| `visual_hierarchy` | Visual hierarchy | 15 |
| `consistency` | Consistency | 10 |
| `controls_and_icon_usage` | Controls and icon usage | 10 |
| `system_feedback` | System feedback | 10 |
| `responsiveness` | Responsiveness | 10 |
| `workflow_efficiency` | Workflow efficiency | 5 |

## Math and the unknowns convention

- **Points** per rated category = `weight × rating / 4`.
- **Raw points** = sum of points, out of 100. Unknown categories add 0.
- **Coverage** = sum of the weights of rated categories (a percent of 100).
- **Score** = `raw / coverage × 100` — the score over the rated categories, normalized to 100. If nothing is rated there is no score.

**Headline = Score, always printed with coverage and raw**, e.g. `Score 77.1/100 | coverage 60% | raw 46.25/100`. This way an unknown is never treated as a zero without saying so, and a partial audit is never presented as complete.

- Before/after comparisons are like-for-like only when both rate the same categories. If coverage changed, say so and compare per-category rows. `score_ui.py` warns when this happens.
- A category missing from the input is treated as unknown and listed.
- Ratings must be integers 0–4; no half points.

## Category criteria

### Task completion (20)
Can users finish the app's core tasks?
- **0** — One or more core tasks cannot be completed (broken flow, dead end, blocking error).
- **1** — Core tasks complete only with workarounds, guessing, or outside help; frequent errors.
- **2** — Core tasks complete, but with notable friction: unclear next step, hidden required controls, confusing errors.
- **3** — Core tasks complete smoothly; minor friction in secondary tasks or edge cases.
- **4** — All inspected core and secondary tasks complete without hesitation; errors are prevented or easy to recover from (undo, clear messages).

### Accessibility (20)
Keyboard, focus, contrast, accessible names, structure. See `accessibility.md`. A 3 or 4 requires evidence for each check, not assumption.
- **0** — Core tasks impossible by keyboard or with a screen reader (keyboard traps, unnamed core controls, unreadable contrast).
- **1** — Many failures: several unnamed icon buttons, missing or invisible focus, body text below 4.5:1, mouse-only interactions.
- **2** — Mostly operable, with recurring gaps: some unnamed controls, weak focus indicators, some contrast failures, custom widgets without proper roles or keys.
- **3** — Keyboard and names work across inspected screens; focus is visible; contrast passes on measured samples; only minor issues (e.g. a few small targets, a missing live region).
- **4** — Every inspected screen passes the checks in `accessibility.md` with evidence; custom widgets follow the APG keyboard patterns; status messages are announced.

### Visual hierarchy (15)
Does the eye land on what matters? Is text volume proportionate?
- **0** — No discernible hierarchy; everything competes; walls of text or controls.
- **1** — Weak hierarchy: several equally loud primary-looking actions, dense explanatory text, headings that don't structure the page.
- **2** — Hierarchy exists but is diluted by redundant labels, repeated instructions, or too many emphasized elements.
- **3** — Clear primary action and section structure; small pockets of clutter or excess text.
- **4** — One clear primary action per view, scannable headings, concise copy; secondary actions visibly subordinate.

### Consistency (10)
Spacing, typography, alignment, color, components and wording.
- **0** — Each screen looks like a different app.
- **1** — Frequent inconsistency: mixed component libraries or icon sets, ad-hoc spacing and colors, the same action named differently.
- **2** — A design system or tokens exist but are often bypassed.
- **3** — Consistent with a few one-off deviations.
- **4** — Tokens and shared components used throughout; the same function always has the same icon, label and position.

### Controls and icon usage (10)
The right control for the job, and icons used well.
- **0** — Controls are misleading or wrong for the job (e.g. unlabeled ambiguous icons for critical actions, text links acting as buttons everywhere).
- **1** — Every action spelled out as a text button, or the opposite: cryptic icon-only controls without names or tooltips.
- **2** — Some good patterns, but missed opportunities: long button rows that should be a toolbar or overflow menu, tabs vs toggles misused, icons without tooltips.
- **3** — Mostly appropriate: recognizable icons for frequent actions, labels kept for important or ambiguous ones, menus for secondary actions; minor gaps.
- **4** — Compact, well-grouped toolbars; icon-only only for recognizable glyphs and always with an accessible name and tooltip; destructive actions labeled; dropdowns, tabs and context menus used where they fit, with visible alternatives to context menus.

### System feedback (10)
Does the UI keep users informed?
- **0** — Actions give no feedback; failures are silent.
- **1** — Feedback is sparse or misleading (spinners that never end, generic "Error").
- **2** — Feedback exists for main actions but is inconsistent; loading, empty and error states often missing.
- **3** — Loading, success, empty and error states for most flows; error messages say what went wrong.
- **4** — Timely feedback everywhere; errors say what happened and how to fix it; destructive actions confirm or offer undo.

### Responsiveness (10)
Desktop, tablet and mobile layouts.
- **0** — Unusable at one of the target sizes (content cut off, controls unreachable).
- **1** — Works at one size only; others need two-dimensional scrolling or have overlapping elements.
- **2** — Adapts, but with problems: cramped toolbars, small touch targets, hover-only affordances on touch.
- **3** — Good at all inspected sizes with minor issues.
- **4** — Each inspected size has a deliberate layout; toolbars collapse into menus sensibly; touch targets adequate; no reflow loss at 320 CSS px width.

### Workflow efficiency (5)
Clicks, steps and accelerators for frequent tasks.
- **0** — Frequent tasks take excessive steps or force re-entering data.
- **1** — Frequent tasks are slow; no accelerators; avoidable confirmations or page hops.
- **2** — Reasonable for novices but nothing for experts (no shortcuts, bulk actions, or remembered settings).
- **3** — Efficient common paths, some accelerators.
- **4** — Minimal steps for frequent tasks; accelerators for experts (shortcuts, context menus, command palette, bulk actions) that duplicate, never replace, visible paths.

## Heuristic lens

Use Nielsen's 10 usability heuristics (NN/g) as prompts while rating: visibility of system status → System feedback; match with the real world, recognition rather than recall → Controls and icon usage; consistency and standards → Consistency; aesthetic and minimalist design → Visual hierarchy; flexibility and efficiency of use → Workflow efficiency; error prevention and error recovery → Task completion and System feedback.

## Severity and effort for findings

- **Critical** — blocks a core task or excludes users (e.g. keyboard trap). **High** — major friction or accessibility failure on a core path. **Medium** — friction on secondary paths or recurring polish issues. **Low** — cosmetic.
- **Effort**: **S** (under an hour, local change), **M** (a component or a few screens), **L** (cross-cutting or design-system change).
- Order the list by severity, then by lowest effort.

## Example input

```json
{"label": "before",
 "ratings": {"task_completion": 3, "accessibility": "unknown", "visual_hierarchy": 2,
             "consistency": 3, "controls_and_icon_usage": 1, "system_feedback": 2,
             "responsiveness": 2, "workflow_efficiency": 2}}
```

Display names ("Controls and icon usage") are accepted as keys too.
