# CivicTrack — Diagrams

Final diagrams for the implemented system (plan Section 15). All are
Mermaid sources in Markdown so they stay version-controlled and editable.
There is no officer "request clarification" flow and no separate
"accepted" status in v1.

| # | Diagram | File |
|---|---|---|
| 1 | Use case | [use-case.md](use-case.md) |
| 2 | Class | [class-diagram.md](class-diagram.md) |
| 3 | Activity | [activity-diagram.md](activity-diagram.md) |
| 4–6 | Sequence (submission+duplicates, assignment+resolution, verification/reopening) | [sequence-diagrams.md](sequence-diagrams.md) |
| 7 | State machine | [state-machine.md](state-machine.md) |
| 8 | ER (13 tables) | [er-diagram.md](er-diagram.md) |
| 9–10 | DFD Level 0 and Level 1 | [dfd.md](dfd.md) |
| 11 | Component | [component-diagram.md](component-diagram.md) |
| 12 | Deployment | [deployment-diagram.md](deployment-diagram.md) |

> College-required diagram list: **TBD** — confirm with the college; this
> set covers the plan's Section 15 list, so any subset can be lifted into
> the report.

## Rendering / exporting for the report

- **GitHub / VS Code:** Mermaid blocks render automatically on GitHub;
  in VS Code use a Mermaid preview extension.
- **PNG/SVG export:** paste a block into <https://mermaid.live> and
  download PNG/SVG, or use the Mermaid CLI:
  `npx @mermaid-js/mermaid-cli -i diagram.md -o diagram.png`
  (extract the fenced block first if your CLI version needs raw Mermaid).
- Keep the `.md` sources as the editable originals; exported images are
  report artefacts, not source.
