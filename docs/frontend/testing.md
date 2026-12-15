# Frontend Testing Convention

## Why tests are centralized

Frontend tests live under `frontend/client/src/test/`. Production code stays in
its source directories (`components/`, `pages/`, `hooks/`, `lib/`, `utils/`).
Centralizing tests improves discoverability, consistency, and maintainability.

## Directory structure

```text
src/test/
├── reactHarness.tsx        # Shared mount/act harness (not a test)
├── jobs/                   # Feature: jobs board
│   ├── components/         # Component tests
│   ├── hooks/              # Hook tests
│   ├── lib/                # Library/utility tests
│   └── pages/              # Page tests
└── utils/                  # Shared utility tests
```

Only create directories justified by actual tests.

## Feature ownership

Group tests by the feature they validate. A test belongs to the feature whose
production code it exercises, not to the directory where the code lives.

## Naming conventions

- Test files: `<Name>.test.ts` or `<Name>.test.tsx`.
- Shared harness/utilities: not named `.test.*`.

## Shared infrastructure

- `reactHarness.tsx` provides `mount`, `click`, `typeInto`, `chooseOption`, `text`,
  `cleanupMounted`.
- Shared mocks and fixtures belong in `src/test/shared/` (or feature `mocks/`/`fixtures/`).

## Running tests

From `frontend/`:

- `npm run test` — run all tests once.
- `npm run test:watch` — watch mode.
- `npm run test:coverage` — run with coverage (enforces thresholds).
- `npm run verify` — lint + typecheck + format + coverage + build.

## Adding a test

1. Pick the feature directory, e.g. `src/test/jobs/components/`.
2. Create `<Component>.test.tsx`.
3. Import production code via the `@/` alias.
4. Import the harness via `@/test/reactHarness`.
5. Run `npm run test` to confirm discovery.
