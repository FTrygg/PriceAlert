#!/usr/bin/env python3
import json
import logging
import smtplib
import time
import os
import re
from datetime import timedelta
from decimal import Decimal, InvalidOperation
from email.message import EmailMessage
from pathlib import Path
from urllib.parse import urljoin

import requests
import tomllib
from bs4 import BeautifulSoup

LOG = logging.getLogger("price_alert")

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

def text_from(soup: BeautifulSoup, item, selector: str) -> str:
    if not selector:
        return ""
    node = item.select_one(selector)
    return " ".join(node.get_text(" ", strip=True).split()) if node else ""


def parse_price(raw: str) -> Decimal | None:
    if not raw:
        return None

    cleaned = "".join(ch for ch in raw if ch.isdigit() or ch in ".,")
    if not cleaned:
        return None

    if "." in cleaned and "," in cleaned:
        decimal_separator = "." if cleaned.rfind(".") > cleaned.rfind(",") else ","
        thousands_separator = "," if decimal_separator == "." else "."
        cleaned = cleaned.replace(thousands_separator, "")
        cleaned = cleaned.replace(decimal_separator, ".")
    elif "," in cleaned:
        cleaned = cleaned.replace(".", "").replace(",", ".")

    try:
        return Decimal(cleaned)
    except InvalidOperation:
        return None


def fetch_items(session: requests.Session, site: dict, http: dict) -> list:
    headers = {"User-Agent": http.get("user_agent", "PriceAlert/1.0")}
    response = session.get(site["url"], headers=headers, timeout=http.get("timeout_seconds", 20))
    response.raise_for_status()
    soup = BeautifulSoup(response.text, "html.parser")

    selectors = site["selectors"]
    item_selector = selectors["item"]
    items = []

    for item in soup.select(item_selector):
        title = text_from(soup, item, selectors.get("title", ""))
        description = text_from(soup, item, selectors.get("description", ""))
        price_text = text_from(soup, item, selectors["price"])
        price = parse_price(price_text)

        link = ""
        link_selector = selectors.get("link", "")
        if link_selector:
            node = item.select_one(link_selector)
            if node:
                link = node.get("href", "")
        if link:
            link = urljoin(site["url"], link)

        items.append({
            "title": title,
            "description": description,
            "price_text": price_text,
            "price": price,
            "link": link,
        })

    return items


def is_match(item: dict, site: dict) -> bool:
    search_text = f"{item['title']} {item['description']}".lower()
    keywords = [word.lower() for word in site.get("keywords", [])]
    excluded = [word.lower() for word in site.get("exclude_keywords", [])]

    if excluded and any(word in search_text for word in excluded):
        return False
    if not keywords or not any(word in search_text for word in keywords):
        return False

    price = item["price"]
    if price is None:
        return False
    return price <= Decimal(str(site["max_price"]))


def send_email(config: dict, matches: list[dict]) -> None:
    email = config["email"]
    smtp = email["smtp"]

    message = EmailMessage()
    message["Subject"] = email.get("subject", "Price alert found")
    message["From"] = email["from_address"]
    message["To"] = ", ".join(email["to_addresses"])

    lines = ["The following price alerts matched:\n"]
    for match in matches:
        lines.append(f"- {match['title']}")
        lines.append(f"  Price: {match['price_text']}")
        if match["description"]:
            lines.append(f"  Description: {match['description']}")
        if match["link"]:
            lines.append(f"  Link: {match['link']}")
        lines.append("")
    message.set_content("\n".join(lines))

    if smtp.get("use_ssl", False):
        server = smtplib.SMTP_SSL(smtp["host"], smtp["port"])
    else:
        server = smtplib.SMTP(smtp["host"], smtp["port"])

    with server:
        if smtp.get("starttls", True):
            server.starttls()
        username = os.environ.get("SMTP_USERNAME") or smtp.get("username")
        password = os.environ.get("SMTP_PASSWORD") or smtp.get("password")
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
    state_path = Path(config["app"].get("state_file", "/data/seen.json"))
    seen = load_state(state_path)
    new_matches = []

    with requests.Session() as session:
        for site in config["sites"]:
            try:
                for item in fetch_items(session, site, config.get("http", {})):
                    if not is_match(item, site):
                        continue

                    key = item["link"] or f"{site['name']}|{item['title']}|{item['price_text']}"
                    if key not in seen:
                        seen.add(key)
                        new_matches.append({**item, "site": site["name"]})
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
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    #config_path = Path(os.environ.get("CONFIG_FILE", "/config/config.toml"))
    config_path = Path(__file__).parent.parent / "config" / "config.toml"
    config = load_config(str(config_path))
    interval = parse_seconds(config["app"].get("interval", "1d"))
    print(interval)


#def main() -> None:
#    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
#    config_path = Path(os.environ.get("CONFIG_FILE", "/config/config.toml"))
#    config = load_config(str(config_path))
#
#    interval = int(config["app"].get("interval_seconds", 900))
#    run_once(config)
#
#    if not config["app"].get("run_once", False):
#        while True:
#            time.sleep(interval)
#            run_once(config)


if __name__ == "__main__":
    main()
