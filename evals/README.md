# nve skill evals (ADR 050)

Run before each release, not on every push: they are real, billed model runs.

- `gate-g1-before-cutting/`, `render-luon-uses-force/`, `custom-code-outside-install/`: workflow cases in the
  `claude plugin eval` layout (prompt.md, case.yaml, graders/, files/). The input is a 4 s synthetic clip, never
  user media. Run from the repo root, which is the plugin (`.claude-plugin/`), so `core/` is inside the eval
  sandbox: `claude plugin eval . --allow-tools Write,Edit,Bash --scaffold --ablation none`. They live here, not in
  `skills/nve/`, because `claude plugin eval` refuses an eval dir inside a loaded component folder.
  Results go to `evals/results/` (git-ignored).
- `trigger-queries.json`: 6 should-trigger and 4 near-miss queries for the description, in the format the
  skill-creator description loop reads (`--eval-set`).

These folders are excluded from the cloud zips (`editions/cloud-*.json`).

The sandbox has no network to pypi.org or Hugging Face and no API keys, so no transcription engine works there:
the clip has a tone, not speech, and the prompts ask for no captions. The custom-code case starts with `/nve` so
it tests where code goes once the skill runs, not whether a generic request triggers it (that is what
`trigger-queries.json` is for).
