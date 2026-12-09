# Contributing

Thanks for helping. This is a small project with one maintainer, so focused changes are the easiest to review.

## Reporting a bug

Open an issue and include the plugin version, your QGIS version and operating system, the area or layer you used, and the message from the QGIS log (View, Panels, Log Messages).

## Suggesting a change

For anything bigger than a small fix, open an issue first so we can agree on the approach before you write code.

## Pull requests

1. Fork the repository and branch from `main`.
2. Keep the pull request to one change, and add or update tests where there are any.
3. Run the checks:

```sh
./check.sh
pytest
```

`check.sh` builds the upload zip and runs the scanners plugins.qgis.org runs on it (bandit and detect-secrets block an upload, flake8 is advisory). It needs [uv](https://docs.astral.sh/uv/). `pytest` runs the tests in `tests/`.

Then load the plugin in QGIS (3.38 or later) and try the change on a real area.

4. Say in the pull request what changed and why.

By contributing, you agree that your work is released under this repository's license (GPL-2.0, see [LICENSE](LICENSE)).

## Security

Please don't open a public issue for a security problem. Report it privately: on this repository's **Security** tab, choose **Report a vulnerability**, and say how to reproduce it.

## Code of conduct

This project follows the [Code of Conduct](CODE_OF_CONDUCT.md).
