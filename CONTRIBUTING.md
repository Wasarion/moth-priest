# Contributing

Thanks for helping. Small, focused pull requests are easiest to review.

- Plugin code uses only the Python standard library plus what MO2 ships (`mobase`, PyQt6). Please keep it that way, so users have nothing to install.
- Every `mobase` call must run on MO2's GUI thread: register new tools through `Mo2Tools.tools()` and leave `main_thread=True` unless the tool never touches `mobase`.
- Tools that change MO2 state must set `writes=True`.
- Run `pyright` and `QT_QPA_PLATFORM=offscreen python tests/test_e2e.py` before opening a PR, and extend the fake organizer in `tests/test_e2e.py` for new tools.
- Say which MO2 version and game you tested on.

## Making a release

1. `VERSION` in `mo2_mcp/plugin.py` and the top section of `CHANGELOG.md` say the version to release (both come in through a pull request).
2. On GitHub: **Releases → Draft a new release**, with the tag `v` + that version (`v2.0.0` for version 2.0.0), then **Publish**.
3. The workflow "Release zip" builds `Moth-Priest-<version>.zip` and attaches it to the release a minute later. If the tag and the version don't agree, it stops and attaches nothing: delete the release and its tag and make it again with the right tag.
4. Upload that same zip to Nexus Mods.

To look at the zip without releasing: every CI run keeps one as a download (`moth-priest-zip`), and `python tools/build_release.py` builds it on your own PC into `dist/`.

By contributing you agree that your contribution is licensed under GPL-3.0-or-later.
