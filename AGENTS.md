# MacroTrack development guidelines

- Annotate all function and method parameters and return types, including test
  functions, fixtures, nested functions and helpers. Test functions return
  `None`; annotate yielding fixtures with an appropriate iterator/generator type.
- Keep mypy in strict mode for application code, tests and Alembic migrations.
  Use precise types and runtime narrowing. Do not hide type errors with
  unnecessary `Any`, casts, `# type: ignore` or weaker configuration.
- Before presenting a change for review, run Ruff linting and formatting checks,
  mypy over the entire repository, and pytest. Verify Alembic migrations and
  schema consistency when database models or migrations change.
