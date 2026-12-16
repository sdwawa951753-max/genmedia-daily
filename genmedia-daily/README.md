# US GenMedia Daily

Every weekday at 8:00 AM Pacific a GitHub Action runs `scripts/generate.py`. It sends
`prompts/us_genmedia.md` to Claude with web search, adds the new edition to `site/editions.json`,
appends to the dedup log in `reports/`, and publishes `site/` to GitHub Pages.

Edit the watchlist or rules by editing `prompts/us_genmedia.md`. No code change needed.

## One-time setup
1. Create a **public** GitHub repo and push this folder to `main`.
2. Settings > Secrets and variables > Actions > New repository secret: `ANTHROPIC_API_KEY`.
3. Settings > Pages > Source: **GitHub Actions**.
4. Actions tab > "Daily GenMedia edition" > Run workflow (first run, also tests the setup).
5. Share the URL shown on the Pages settings page (`https://<user>.github.io/<repo>/`).

## Notes
- The cron runs at 16:00 UTC, which is 8 AM PST and 9 AM PDT.
- GitHub pauses scheduled workflows after 60 days without repo activity. The daily data commit counts as activity.
- Each run uses up to 40 searches and 15 fetches on Claude Opus 5.5. Check your usage after the first run.
- Opening `site/index.html` from disk won't load data (browsers block `fetch` on file URLs). Use `python -m http.server -d site`.
