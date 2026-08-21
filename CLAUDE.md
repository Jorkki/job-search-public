# Job Search App — Claude Instructions

## Development Workflow

Every feature and bug fix must follow this process:

1. **Linear issue first** — create a Linear issue before writing any code. Link the issue in the commit message and PR description.
2. **Comment reasoning to the issue** — before implementing, post a comment to the Linear issue explaining the approach, key decisions, and any trade-offs considered. As work progresses, add further comments for non-obvious steps, root causes found, or significant changes of direction.
3. **Branch per issue** — create a dedicated git branch named after the issue (e.g. `feature/JOR-12-add-export` or `fix/JOR-15-tracker-crash`). Never develop directly on `main`.
4. **Merge via PR** — push the branch and open a GitHub PR. Merge to `main` only after the work is complete on the branch.
5. **Comment and close the issue** — after merging, post a summary comment to the Linear issue describing what was implemented (files changed, key decisions, approach), then mark the issue as **Done**.

### Branch naming convention
`<type>/JOB-<id>-<short-description>`

Examples:
- `feature/JOB-12-export-applied-jobs`
- `fix/JOB-15-tracker-analyze-crash`
- `chore/JOB-18-update-dependencies`

### Commit message convention
Include the Linear issue reference:

```
<type>(<scope>): <summary>

<body>

JOB-12 | https://claude.ai/code/session_...
```

## Project Structure

See `NOTES.md` for full architecture, scraper notes, CLI usage, and next steps.
