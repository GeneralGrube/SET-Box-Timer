# SET-Box Rewrite

The rewrite is a Streamlit companion app for the physical SET-Box. See [PRD.md](PRD.md) for the approved behavior and acceptance criteria.

## Setup links shown in the app

The start screen links to this README and the GitHub repository. Once the repository is published, set `SETBOX_REPOSITORY_URL` to its URL. The default is an intentional placeholder (`https://github.com/OWNER/REPOSITORY`).

```powershell
$env:SETBOX_REPOSITORY_URL = "https://github.com/OWNER/REPOSITORY"
```

By default, the README link is built as `SETBOX_REPOSITORY_URL/blob/main/SET-Box_rewrite/README.md`. Set `SETBOX_README_URL` separately if the repository uses a different path.

## Run locally

Use the existing Conda environment:

```powershell
conda activate streamlit
python -m streamlit run app.py
```

Local runs use `data\highscores.json` when no `connections.gsheets` configuration is available. On first local startup, the rewrite imports legacy high scores from `..\SET-Box\highscores.json` into that file; the original is not modified. A working configured Google Sheets connection is used exclusively for shared scores.

To reuse the existing local Google Sheets credentials without copying them into this folder:

```powershell
$env:STREAMLIT_SECRETS_FILES = (Resolve-Path ..\SET-Box\.streamlit\secrets.toml).Path
python -m streamlit run app.py
```

If that file is absent, leave `STREAMLIT_SECRETS_FILES` unset. For a hosted deployment, configure the existing `connections.gsheets` values in the host's Streamlit secrets manager. Never commit credentials.

## High-score availability

The app detects common hosted environments, including Streamlit Community Cloud, Google Cloud Run, Azure App Service, Heroku, Render, Fly.io, Railway, Vercel, Hugging Face Spaces, Replit, GitHub Codespaces, and Kubernetes. It also treats access through a non-local browser URL as online. If your deployment is not detected automatically, set `SETBOX_DEPLOYMENT` to `online` or `local`:

```powershell
$env:SETBOX_DEPLOYMENT = "online"
```

- **Local, without Google Sheets configured:** scores are loaded from and saved to local JSON.
- **Google Sheets configured and connection working:** shared high scores are loaded from and saved to Google Sheets.
- **Online without Google Sheets, or with a configured connection that fails:** no persistent high-score store is used. Scores remain available for the current app session only.

The app shows the detected score availability on its start screen. An online deployment never falls back to local JSON, which may be ephemeral.

Scores from local sessions are added to persistent high scores only after the session is finished and the results page is reached. Session results remain visible during play. The participant count, names, and semester entries are kept for the current app runtime and prefilled for subsequent games; they can be edited during setup.

The optional survey evaluation is off by default. Enable it with the toggle on the start screen. When enabled, the results page shows the survey QR code and requires a study ID for every participant before saving results. Survey-enabled local results are not written to the local score file until those IDs have been entered.

If you intentionally run on a hosted machine with a durable writable filesystem, explicitly set `SETBOX_DEPLOYMENT=local` and `SETBOX_DATA_DIR` to that durable directory. Otherwise, hosted deployments without a working Google Sheets connection remain session-only.

## Tests

```powershell
python -m unittest discover -s tests -v
```

The test suite uses no live Google Sheets credentials or network access.
