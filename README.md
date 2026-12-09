# PriceAlert

A configurable Docker service that watches websites for keyword and price matches, then sends an email alert. It uses Beautiful Soup for HTML parsing and TOML for site and SMTP configuration.

## Setup

1. Copy environment variables:

   ```sh
   cp .env.example .env
   ```

2. Edit `config/config.toml`:

   - Add one `[[sites]]` table per website.
   - Set `url`, `keywords`, `exclude_keywords`, and `max_price`.
   - Set CSS selectors under `[sites.selectors]`.
   - Configure `from_address`, `to_addresses`, and your SMTP server.

3. Start the container:

   ```sh
   docker compose up --build -d
   ```

4. View logs:

   ```sh
   docker compose logs -f price-checker
   ```

## Configuration

The site selector fields are:

- `item`: container for one listing.
- `title`: listing title.
- `description`: listing description or extra searchable text.
- `price`: displayed price.
- `link`: anchor element containing the listing URL.

All selector values use CSS selector syntax. Matching is case-insensitive. A listing is new only when a link or title/price combination has not already been seen.

The `seen.json` state file is stored in the `price-alert-data` Docker volume.

For a one-time check instead of a recurring loop, set `run_once = true` in `config/config.toml`.

## Security

Do not commit `.env`. Docker Compose loads `.env` automatically. SMTP username and password in the environment override values in the TOML file.

## Local Python run

```sh
python -m pip install -r requirements.txt
CONFIG_FILE=config/config.toml python app/price_checker.py
```