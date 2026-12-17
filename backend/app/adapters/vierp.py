"""Passively read Vierp's listing response after normal browser navigation."""
from collections import Counter
from html.parser import HTMLParser
import json
import re
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import TimeoutError as BrowserTimeout

DEFAULT_CONFIG = Path(__file__).resolve().parents[1] / "portals" / "vierp.json"
MAX_RESPONSE_SIZE = 10 * 1024 * 1024


class AuthenticationRequired(Exception):
    pass


class PortalFormatError(Exception):
    pass


def text(value):
    return " ".join(value.split()) if isinstance(value, str) and value.strip() else None


class PlainText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)


def display(value):
    if type(value) in (int, float):
        return str(value)
    if isinstance(value, list) and all(isinstance(item, str) for item in value):
        return ", ".join(filter(None, (display(item) for item in value))) or None
    if isinstance(value, str):
        parser = PlainText()
        parser.feed(value)
        return text(" ".join(parser.parts))
    return None


def money_range(body, low_key, high_key):
    low, high = display(body.get(low_key)), display(body.get(high_key))
    if low and high and low != high:
        return f"{low}–{high}"
    return low or high


class VierpTpoAdapter:
    def __init__(self, config_path=DEFAULT_CONFIG):
        self.config = json.loads(Path(config_path).read_text())
        self.listing_url = self.config["listing_url"]

    def is_listing_response(self, response):
        actual = urlsplit(response.url)
        expected = urlsplit(self.config["listing_response_url"])
        return ((actual.scheme, actual.netloc, actual.path) == (expected.scheme, expected.netloc, expected.path)
                and response.request.method == self.config["listing_method"])

    def scan(self, page, initial_response=None):
        observed = [initial_response] if initial_response else []
        config = self.config

        def capture(response):
            if self.is_listing_response(response):
                observed.append(response)

        page.on("response", capture)
        try:
            navigation = None if initial_response else page.goto(
                self.listing_url, wait_until="domcontentloaded", timeout=35000
            )
            if navigation and navigation.status >= 500:
                raise PortalFormatError(f"Placement page returned HTTP {navigation.status}.")
            for _ in range(60):
                current, expected = urlsplit(page.url), urlsplit(self.listing_url)
                if current.hostname == "accounts.google.com" or (
                    current.hostname == expected.hostname and current.path == "/" and
                    (page.get_by_text(re.compile(r"^\s*" + re.escape(config["login_text"]) + r"\s*$", re.I)).first.is_visible()
                     or page.locator("input[type=password]").first.is_visible())
                ):
                    raise AuthenticationRequired("Vierp requires a manual sign-in.")
                if observed:
                    response = observed[-1]
                    if response.status in (401, 403):
                        raise AuthenticationRequired("Vierp rejected the browser session.")
                    if not response.ok:
                        raise PortalFormatError(f"Placement listing returned HTTP {response.status}.")
                    body = response.body()
                    if len(body) > MAX_RESPONSE_SIZE:
                        raise PortalFormatError("Placement response exceeds the supported size.")
                    try:
                        return self.extract(json.loads(body))
                    except (ValueError, UnicodeError) as error:
                        raise PortalFormatError("Placement response was not JSON.") from error
                page.wait_for_timeout(500)
            raise PortalFormatError("Expected placement response was not observed.")
        except BrowserTimeout as error:
            raise PortalFormatError("Placement page timed out.") from error
        finally:
            page.remove_listener("response", capture)

    def extract(self, body):
        config = self.config
        if not isinstance(body, dict):
            raise PortalFormatError("Placement response is not an object.")
        message = str(body.get("msg", ""))
        if message.strip().casefold().startswith(config["empty_message_prefix"].casefold()):
            return []
        if message != config["success_value"] or not isinstance(body.get(config["items_field"]), list):
            raise PortalFormatError("Placement response does not match the verified format.")
        announcements = {}
        for row in body[config["items_field"]]:
            if not isinstance(row, dict):
                raise PortalFormatError("Placement response contains a malformed record.")
            identifier = row.get(config["id_field"])
            company = text(row.get(config["company_field"]))
            if not company or len(company) > 350 or type(identifier) not in (str, int) or not str(identifier).strip():
                raise PortalFormatError("Placement listing is missing a company name or stable ID.")
            identifier = str(identifier).strip()
            date = text(row.get(config["deadline_date_field"]))
            time = text(row.get(config["deadline_time_field"]))
            data = {key: text(row.get(field)) for key, field in config["fields"].items()}
            data.update(company_name=company, deadline_date=date, deadline_time=time)
            if identifier in announcements and announcements[identifier] != data:
                raise PortalFormatError("Placement response contains conflicting records for one ID.")
            announcements[identifier] = data
        return list(announcements.items())

    def details(self, page, records, limit):
        config = self.config["details"]
        if not records or limit <= 0:
            return []
        failures = []
        names = Counter(data["company_name"] for _, data in records)
        for _, data in records[:limit]:
            company = data["company_name"]
            if names[company] != 1:
                failures.append(company)
                continue
            card = page.locator(config["card_selector"]).filter(has=page.get_by_text(company, exact=True))
            more = card.get_by_role("button", name=config["button_name"], exact=True)
            try:
                with page.expect_response(
                    lambda response: response.url.split("?", 1)[0] == config["response_url"]
                    and response.request.method == "POST",
                    timeout=8000,
                ) as pending:
                    more.click(timeout=5000)
                response = pending.value
                if not response.ok:
                    raise PortalFormatError("Vierp detail request failed.")
                body = response.json()
                if str(body.get("msg")) != self.config["success_value"] or text(body.get("company_name")) != company:
                    raise PortalFormatError("Vierp detail response did not match the selected company.")
                data.update(self.extract_details(body))
            except (BrowserTimeout, PortalFormatError, ValueError, AttributeError):
                failures.append(company)
            finally:
                if urlsplit(page.url).path == config["path"]:
                    page.go_back(wait_until="domcontentloaded", timeout=20000)
        return failures

    def extract_details(self, body):
        config = self.config["details"]
        result = {output: display(body.get(source)) for output, source in config["fields"].items()}
        result["ctc"] = money_range(body, "minpackage", "maxpackage")
        result["internship_stipend"] = money_range(body, "minstipend", "maxstipend")
        for output, (source, columns) in config["table_fields"].items():
            rows = body.get(source)
            if isinstance(rows, list):
                result[output] = "\n".join(" · ".join(filter(None, (display(row.get(column)) for column in columns)))
                                             for row in rows if isinstance(row, dict)).strip() or None
        return result

    def diagnostics(self, page, folder, screenshot=False):
        """Capture authenticated placement content only, without headers, storage or form values."""
        current, listing = urlsplit(page.url), urlsplit(self.listing_url)
        if (current.scheme, current.netloc, current.path) != (listing.scheme, listing.netloc, listing.path):
            return
        main = page.get_by_role("main").first
        if not main.is_visible():
            return
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        captured = main.evaluate("""element => {
            const clone = element.cloneNode(true);
            clone.querySelectorAll('input, textarea, form, [contenteditable], script, style').forEach(e => e.remove());
            const nodes = clone.querySelectorAll('h1,h2,h3,table,[role="alert"],button');
            return {text: clone.textContent.slice(0, 5000), elements: [...nodes].slice(0, 50).map(
                e => ({tag: e.tagName, role: e.getAttribute('role'), text: e.textContent.trim().slice(0, 120)}))};
        }""")
        def redact(value):
            return re.sub(r"[\w.+-]+@[\w.-]+\.[a-z]{2,}|\b\d{6,}\b|\b[A-Za-z0-9_-]{24,}\b",
                          "[redacted]", value, flags=re.I)
        report = {"url": self.listing_url, "title": redact(page.title()), "text": redact(captured["text"]),
                  "elements": [{**node, "text": redact(node["text"])} for node in captured["elements"]]}
        (folder / "placement.json").write_text(json.dumps(report, ensure_ascii=False, indent=2))
        if screenshot:
            main.screenshot(path=folder / "placement.png", animations="disabled",
                            mask=[page.locator("input, textarea, [contenteditable]")], timeout=5000)
