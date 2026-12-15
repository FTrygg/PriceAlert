#!/usr/bin/env python3
import json
import logging
import smtplib
import time
import os
import re
import requests
import tomllib

from dotenv import load_dotenv
from decimal import Decimal, InvalidOperation
from email.message import EmailMessage
from pathlib import Path
from urllib.parse import urljoin
from bs4 import BeautifulSoup

LOG = logging.getLogger("price_alert")
load_dotenv(dotenv_path=Path(__file__).resolve().parent.parent / ".env", override=False)

UNIT_SECONDS = {
    "s": 1,
    "m": 60,
    "h": 3600,
    "d": 86_400,
    "w": 604_800,
}

def parse_seconds(value: str) -> int:
    matches = re.findall(r"(\d+)\s*([smhdw])", value.strip().lower())
    if not matches:
        raise ValueError(f"Invalid time interval: {value!r}")
    return sum(int(amount) * UNIT_SECONDS[unit] for amount, unit in matches)

def load_config(path: str) -> dict:
    with open(path, "rb") as file:
        return tomllib.load(file)

def ensure_config(config_path: Path, example_path: Path | None) -> bool:
    config_path.parent.mkdir(parents=True, exist_ok=True)

    if example_path is not None:
        template_bytes = example_path.read_bytes()
        # Also materialize config_example.toml next to config_path for easy browsing
        target_example = config_path.parent / "config_example.toml"
        if not target_example.exists():
            target_example.write_bytes(template_bytes)
    else:
        template_bytes = STARTER_CONFIG_TOML.encode("utf-8")
        target_example = config_path.parent / "config_example.toml"
        if not target_example.exists():
            target_example.write_bytes(template_bytes)

    if not config_path.exists():
        config_path.write_bytes(template_bytes)
        LOG.warning(
            "Created starter config at %s. Edit it and restart the stack before running checks.",
            config_path,
        )
        return False

    if config_path.read_bytes() == template_bytes:
        LOG.warning(
            "Config at %s still matches the starter template. Edit it before PriceAlert runs.",
            config_path,
        )
        return False

    return True

def parse_price(site: dict, raw: str) -> Decimal | None:
    cleaned = "".join(ch for ch in raw if ch.isdigit() or ch in ".,")
    
    if site.get("decimal_separator", ",") == ",":
        cleaned = cleaned.replace(".", "")
        cleaned = cleaned.replace(",", ".")

    if site.get("decimal_separator", ",") == ".":
        cleaned = cleaned.replace(",", "")

    try:
        return Decimal(cleaned)
    except InvalidOperation:
        return None

def has_any_keyword(text: str, keywords: list[str]) -> bool:
    if not keywords or not text:
        return False

    parts = []
    for kw in keywords:
        escaped = re.escape(kw)
        prefix = r"(?<!\w)" if re.match(r"\w", kw[0]) else ""
        suffix = r"(?!\w)" if re.search(r"\w$", kw[-1]) else ""
        parts.append(f"{prefix}{escaped}{suffix}")

    pattern = re.compile("|".join(parts), flags=re.IGNORECASE)
    return bool(pattern.search(text))

def is_match(text: str, price: Decimal, site: dict) -> bool:
    keywords = site.get("keywords", [])
    if has_any_keyword(text, site.get("exclude_keywords", [])):
        return False
    if not has_any_keyword(text, keywords):
        return False
    if site.get("max_price") is None:
        return True
    return price is not None and price <= Decimal(str(site["max_price"]))

def fetch_item_urls(session: requests.Session, site: dict, http: dict) -> list:
    offer_urls = []
    headers = {"User-Agent": http.get("user_agent", "PriceAlert/1.0")}
    root_url = site["root_url"]
    #remove this at some point, other pages might have a different structure
    page = 1
    while True:
        url = root_url if page == 1 else f"{root_url}?p={page}"
        response = session.get(url, headers=headers, timeout=http.get("timeout_seconds", 20), allow_redirects=False)
        response.raise_for_status()

        if response.status_code == 301 or response.status_code == 302: #then the page does not exist, we are done
            break

        soup = BeautifulSoup(response.text, "html.parser")
        offer_links = soup.find_all("a", class_=site.get("offer_link"))
        offer_urls.extend([
            urljoin(root_url, offer["href"])
            for offer in offer_links
            if offer.get("href")
        ])
        if not offer_links:
            break
        page += 1

    return offer_urls

def get_matches_from_urls(session: requests.Session, urls: list[str], site: dict, http: dict) -> list[dict]:
    matches = []
    for url in urls:
        headers = {"User-Agent": http.get("user_agent", "PriceAlert/1.0")}
        response = session.get(url, headers=headers, timeout=http.get("timeout_seconds", 20))
        response.raise_for_status()
        soup = BeautifulSoup(response.text, "html.parser")
    
        title = soup.find(class_=site['title'])
        title = title.get_text(strip=True) if title else None

        price = soup.find(class_=site["price"])
        price = price.get_text(strip=True) if price else None

        price_val = parse_price(site, price) if price else None

        description = soup.find(class_=site["description"])
        description = description.get_text(separator=" ", strip=True) if description else None

        searchable_text = " ".join(part for part in (title, description) if part)
        LOG.debug(
            "Checking link: %s - %s - %s - %s Match? -> %s",
            url,
            title,
            price_val,
            description,
            is_match(searchable_text, price_val, site),
        )

        if is_match(searchable_text, price_val, site):
            matches.append({
                "site": site["name"],
                "title": title,
                "link": url,
                "price": price_val,
                "price_text": price,
                "description": description,
            })

    return matches




def send_email(config: dict, matches: list[dict]) -> None:
    email = config["email"]

    message = EmailMessage()
    message["Subject"] = email.get("subject", "Price alert found")
    sender = os.environ.get("EMAIL") or email.get("from_address") or email.get("username")
    if not sender:
        raise ValueError("Email sender is not configured; set EMAIL or email.from_address")
    message["From"] = sender

    recipients = email["to_addresses"]
    email_tag = email.get("email_tag")
    if email_tag:
        recipients = [
            addr.split("@")[0] + "+" + email_tag + "@" + addr.split("@")[1]
            if "@" in addr else addr
            for addr in recipients
        ]
    message["To"] = ", ".join(recipients)

    lines = ["The following price alerts matched:\n"]
    
    for match in matches:
        lines.append(f"Found at: {match['site']}")
        lines.append(f"{match['title']}")
        lines.append(f"Price:\t {match['price_text']}")
        lines.append(f"Link:\t {match['link']}")
        lines.append(f"Description:\n {match['description']}\n")
       
    message.set_content("\n".join(lines))

    if email.get("use_ssl", False):
        server = smtplib.SMTP_SSL(email["smtp_server"], email["smtp_port"])
    else:
        server = smtplib.SMTP(email["smtp_server"], email["smtp_port"])
        server.starttls()

    with server:
        username = os.environ.get("EMAIL") or email.get("username") or sender
        password = os.environ.get("EMAIL_API_KEY") or email.get("password")
        if username:
            server.login(username, password or "")
        server.send_message(message)


def load_state(path: Path) -> set[str]:
    if not path.exists():
        return set()
    try:
        return set(json.loads(path.read_text(encoding="utf-8")))
    except (json.JSONDecodeError, OSError):
        return set()


def save_state(path: Path, state: set[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(sorted(state), indent=2), encoding="utf-8")


def run_once(config: dict) -> None:
    default_state = Path(__file__).parent.parent / "data" / "seen.json"
    state_path = Path(os.environ.get("STATE_FILE", str(default_state)))


    seen = load_state(state_path)
    new_matches = []

    with requests.Session() as session:
        for site in config["sites"]:
            try:
                urls = fetch_item_urls(session, site, config.get("http", {}))
                matches = get_matches_from_urls(session, urls, site, config.get("http", {}))

                for match in matches:
                    if match["link"] not in seen:
                        seen.add(match["link"])
                        new_matches.append(match)


            except requests.RequestException as exc:
                LOG.error("Could not check %s: %s", site["name"], exc)
            except Exception:
                LOG.exception("Unexpected error while checking %s", site["name"])

    if new_matches:
        try:
            send_email(config, new_matches)
            save_state(state_path, seen)
            LOG.info("Sent alert for %d new match(es)", len(new_matches))
        except Exception:
            LOG.exception("Could not send email")

def main() -> None:
    logging.basicConfig(level=logging.DEBUG, format="%(asctime)s %(levelname)s %(message)s")
    project_dir = Path(__file__).resolve().parent.parent
    default_config = project_dir / "config" / "config.toml"
    config_path = Path(os.environ.get("CONFIG_FILE", str(default_config)))
    config_path.parent.mkdir(parents=True, exist_ok=True)

    example_candidates = (
        config_path.parent / "config_example.toml",
        project_dir / "config" / "config_example.toml",
        Path("/config/config_example.toml"),
    )
    example_path = next((path for path in example_candidates if path.is_file()), None)
    if example_path is None:
        raise FileNotFoundError(
            "Could not find config_example.toml beside the config file or in the application config directory."
        )

    if not ensure_config(config_path, example_path):
        return

    config = load_config(str(config_path))
    interval = parse_seconds(config["app"].get("interval", "1d"))

    run_once(config)

    if not config["app"].get("run_once", False):
        while True:
            time.sleep(interval)
            LOG.debug(f"Sleeping for {interval} seconds before next check...")
            run_once(config)

if __name__ == "__main__":
    main()
