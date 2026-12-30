# QueryMind interface design

Use a dark industrial workbench with Swiss-inspired typography, restrained amber accents, and a hybrid chat-and-analytics layout. The workspace pairs a natural-language question composer with results directly below each question. Every question runs independently. A collapsible sidebar provides navigation, and a collapsible technical inspector starts closed. Show actual provider and retrieval mode when the response supplies them.

## Tokens

| Use | Value |
| --- | --- |
| Background | `#151515` |
| Workspace | `#1D1D1D` |
| Surface | `#252525` |
| Structural border | `#383838` |
| Accent and focus | `#DCA15E` |
| Primary text | `#EDECE8` |
| Secondary text | `#A3A3A0` |
| Success | `#72B58A` |
| Warning | `#D9AF61` |
| Error | `#E17C76` |
| Information | `#8AB7C7` |
| Interactive control border | `#747471` for control contrast |
| Spacing | `4, 8, 12, 16, 24, 32px` |
| Corners | `0–4px` |
| Body size | `14–16px` |

Use IBM Plex Sans for interface text and IBM Plex Mono for tabular values and SQL. Batch 07A serves the Latin WOFF2 files from Fontsource IBM Plex Sans 5.3.1 and IBM Plex Mono 5.3.2 locally under their accompanying SIL Open Font Licenses. System fonts cover other characters.

## Layout and interaction

Keep density balanced with structured panes, subtle dividers, aligned data, and deliberate whitespace. Use rectangular controls and consistent outline icons. Reserve color for interaction and meaningful states, and identify states in text. Provide visible focus, accessible names, keyboard navigation, and scrollable result regions. Keep the layout usable on narrow screens and honor reduced-motion preferences.

Avoid gradients, glows, glass effects, pills, nested or excessive cards, decorative badges, AI sparkle icons, oversized headings, marketing copy, and unnecessary animations. Every visible control must perform an implemented action.

Serve HTML, CSS, and vanilla JavaScript through FastAPI. Show the active database filename in the workspace and prefill the composer when a user picks a Chinook example. The requested provider is a composer setting. The result displays the actual provider activity and retrieval mode when available. Use the sidebar for saved results and show current-session queries there while they remain unsaved. Mark the active query in navigation. On narrow screens keep the history toggle visible and move focus to the result heading after opening an entry.

The history and inspector use mirrored desktop reveals. Their contents stay stationary while the foreground covers move for about 500 ms. The workspace reclaims space after a panel closes and keeps its controls accessible in all four panel states. Stacked panes reveal vertically. Both toggles report expansion state, closed panels are inert, Escape restores toggle focus, and reduced motion skips the transition.

Charts use the same rows as the table. Use a single accent series, subdued grid lines, descriptive labels, and a text alternative that points to the exact values in the keyboard-accessible table. Use locale-aware numbers in result tables, metrics, and tooltips. Present metric cards as a single row or responsive grid. Collapse the table when the metrics cover every cell. Chart animation is disabled. Use native disclosures to keep the inspector compact and offer highlighted SQL with a copy button.

Show a per-result CSV action and label exports that contain a truncated result. Provide a keyboard-accessible confirmation dialog with Cancel initially focused before clearing all saved queries. Individual deletion applies to one saved query.
