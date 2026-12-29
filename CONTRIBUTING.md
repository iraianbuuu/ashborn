# Contributing

Open an issue before a large change. Small fixes can go straight to a pull request.

## Make a change

1. Write a failing test for a bug or new behaviour, then the smallest fix.
2. Run the checks:

   ```
   python3 -m pytest tests skills/daily-retro/test_session_stats.py
   uvx ruff check --select E9,F --exclude tests .
   python3 check_private.py --generic
   ```

3. Add a line under "Unreleased" in `CHANGELOG.md` when a user would notice the change.

`check_private.py` refuses secrets and home paths. Without `--generic`, it also refuses the words in your own git-ignored `.private-terms` file.

Hooks and scripts use the Python standard library only. Third-party skills are linked from `docs/plugins.md`, not copied.

## Release

For maintainers:

1. Set the new number in `VERSION`, and move the "Unreleased" lines in `CHANGELOG.md` under it.
2. Merge that change to `main` with CI passing.
3. Tag it: `git tag v0.1.0 && git push origin v0.1.0`, with your version.

The release workflow runs the tests, checks that the tag matches `VERSION`, and publishes the changelog section as a GitHub release.
