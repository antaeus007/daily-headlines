# Daily Headlines

Headlines from eleven business publications, tagged and filterable, with a random archive of the last five years. Built to run as a home-screen app on iPad.

- **How it updates:** GitHub Actions runs `build.py` every hour, fetches the feeds and publishes the page with fresh `data/` files to GitHub Pages (`.github/workflows/publish.yml`). The **Refresh** button loads the latest hourly copy and draws a new set of archive articles.
- **On iPad:** open the site in Safari, tap **Share → Add to Home Screen**.
- **Run locally:** `python build.py`, then `python -m http.server` and open http://localhost:8000.

`feeds.py` is the feed and tagging code shared with the desktop version of the app.
