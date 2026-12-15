# PriceAlert

A configurable Docker service that watches websites for keyword and price matches, then sends an email alert. It uses Beautiful Soup for HTML parsing and TOML for site and SMTP configuration.

## Docker setup

1. Create the environment file:

   ```sh
   cp .env.example .env
   ```

   Set `EMAIL` to the SMTP login/sender address and `EMAIL_API_KEY` to the provider password or app password.

2. Start the service once to generate the configuration if it does not exist:

   ```sh
   docker compose up --build -d
   ```

   The service creates `config/config.toml` from `config/config_example.toml` and exits without checking any websites. Edit the generated file, then start the service again. It will refuse to run while the config still matches the example.

   - Add one `[[sites]]` table per website.
   - Set `root_url`, `keywords`, `exclude_keywords`, and `max_price`.
   - Set `offer_link`, `title`, `description`, and `price` CSS selectors.
   - Configure `to_addresses`, `smtp_server`, and `smtp_port` in `[email]`.

3. Start the configured container:

   ```sh
   docker compose up -d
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

The `seen.json` state file is stored in the `price-alert-data` Docker volume at `/data/seen.json`. Relative offer URLs are resolved against the site root URL.

For a one-time check instead of a recurring loop, set `run_once = true` in `config/config.toml`.

## Security

Do not commit `.env` or `config/config.toml`. Docker Compose loads `.env` automatically and mounts the `config` directory so the service can create `config/config.toml` on first launch.

`EMAIL` and `EMAIL_API_KEY` override optional `email.username`, `email.from_address`, and `email.password` values in the TOML file. Prefer environment variables for secrets.

## Local Python run

```sh
python -m pip install -r requirements.txt
CONFIG_FILE=config/config.toml python app/price_checker.py
```

On Windows PowerShell, set the environment variables with:

```powershell
$env:CONFIG_FILE="config/config.toml"
$env:STATE_FILE="data/seen.json"
python app/price_checker.py
```