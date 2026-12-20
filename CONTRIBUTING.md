# Contributing

Thank you for helping. Two kinds of contribution matter most right now:

1. **Real-device results.** Run the demo on an old phone and report it.
   [docs/device-test-matrix.md](docs/device-test-matrix.md) explains how.
2. **Fixes that keep the old-browser floor.**
   - Phone UI JavaScript stays ES5: no build step, no `fetch`, no modules,
     no `innerHTML`.
   - `python -m pytest` lints for this.

Before opening a pull request:

```bash
python -m pip install -r requirements-dev.txt
python -m playwright install chromium
python -m pytest
```

Ground rules:

- **Synthetic data only** in fixtures, tests, screenshots and the demo.
  That means fictional shops and no personal data.
- **No secrets in git**, ever.
- **No new runtime dependency** without a reason in the pull request.
  Pin it in `requirements.txt`.
- **Write your own code.** Do not paste code under an incompatible licence
  (this project is MIT).
