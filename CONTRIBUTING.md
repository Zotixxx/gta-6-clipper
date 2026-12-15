# Contributing

Thanks for helping improve GTA 6 Clipper. Contributions can include bug fixes,
documentation, testing on different systems, and focused feature improvements.

## Before you start

- Search existing issues and pull requests to avoid duplicate work.
- For a large change, open an issue first to agree on the approach.
- Use media that you own or have permission to test and share. Do not commit
  generated videos, private creator footage, model downloads, or runtime data.
- Never include API keys, cookies, passwords, Instagram sessions, or other
  secrets in issues, logs, screenshots, tests, or commits.

## Set up the project

On Windows, follow the repository [Quick start](README.md#quick-start):

```powershell
.\setup.ps1
.\.venv\Scripts\Activate.ps1
```

On macOS or Linux, install Python 3.12 or 3.13 and FFmpeg, then install the
requirements:

```sh
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

## Make and verify a change

1. Create a focused branch from `main`.
2. Keep the change scoped and follow the existing Python style and patterns.
3. Add or update tests for behavior you change.
4. Run the test suite from the repository root:

   ```sh
   python -m unittest discover -s tests -v
   ```

5. Run `git diff --check` and review the files you intend to commit.

Tests must not upload to Instagram, call paid/cloud LLM services, download
large media, or require real credentials. Mock external services and keep
fixtures small.

## Open a pull request

- Explain the problem and the solution, including any user-facing changes.
- List the tests and platforms you ran.
- Update the README when setup or command behavior changes.
- Include screenshots or short media only when useful and permitted.
- Keep each pull request focused; avoid committing environment folders,
  generated output, credentials, or unrelated formatting changes.

The project uses the MIT License. By submitting a contribution, you agree
that it may be distributed under that license.
