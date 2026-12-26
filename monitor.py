import json
import os
import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
from pathlib import Path

import requests
from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError

URL = (
    "https://www.toyoko-inn.com/eng/search/result/room_plan/"
    "?hotel=00291&start=2027-04-28&end=2027-04-29&room=1&people=2"
    "&smoking=noSmoking&tab=roomType&sort=recommend"
)
ROOM_TYPES = ["Economy Double", "Double"]
START = date(2027, 4, 15)
END = date(2027, 5, 22)
STATE_FILE = Path("availability_state.json")


def target_dates():
    result = set()
    current = START
    while current <= END:
        result.add(current.isoformat())
        current += timedelta(days=1)
    return result



def save_calendar_diagnostics(page, room_name, dialog):
    """Capture the rendered calendar when its structure doesn't match our parser."""
    diagnostics = Path("diagnostics")
    diagnostics.mkdir(exist_ok=True)
    safe_name = re.sub(r"[^a-z0-9]+", "-", room_name.lower()).strip("-")
    screenshot_path = diagnostics / f"{safe_name}.png"
    dialog_html_path = diagnostics / f"{safe_name}-dialog.html"
    page_html_path = diagnostics / f"{safe_name}-page.html"

    page.screenshot(path=str(screenshot_path), full_page=True)
    dialog_html_path.write_text(
        dialog.evaluate("(element) => element.outerHTML"),
        encoding="utf-8",
    )
    page_html_path.write_text(page.content(), encoding="utf-8")

    print(f"Saved calendar diagnostics: {screenshot_path}, "
          f"{dialog_html_path}, {page_html_path}")
    print(f"Dialog text preview: {dialog.inner_text()[:1500]!r}")
    print("Calendar-like elements:",
          dialog.locator("[id], button, td").count())


def read_room_availability(page, room_name):
    page.goto(URL, wait_until="domcontentloaded", timeout=60000)

    try:
        page.get_by_role("button", name="Availability Calendar", exact=True).first.wait_for(
            state="visible", timeout=45000
        )
    except PlaywrightTimeoutError as exc:
        raise RuntimeError(
            "The room listings or Availability Calendar buttons did not load."
        ) from exc

    room_label = page.get_by_text(room_name, exact=True).first
    room_label.wait_for(state="visible", timeout=30000)
    room_card = room_label.locator(
        "xpath=ancestor::*[.//button[normalize-space(.)='Availability Calendar']][1]"
    )

    if room_card.count() == 0:
        raise RuntimeError(f"Could not locate the listing card for {room_name!r}.")

    calendar_button = room_card.get_by_role(
        "button", name="Availability Calendar", exact=True
    )
    calendar_button.click()

    # The site also has an unrelated, hidden consent dialog. Select the
    # first (visible calendar) dialog rather than the strict multi-match locator.
    dialog = page.locator('[role="dialog"]').first
    dialog.wait_for(state="visible", timeout=30000)

    # Wait for each requested month individually. Waiting for any visible date
    # button is insufficient: the next month can render while the previous
    # month is still showing a loading spinner (as happened for April 2027).
    requested_months = []
    current_month = START.replace(day=1)
    while current_month <= END:
        requested_months.append(current_month.strftime("%Y-%m"))
        if current_month.month == 12:
            current_month = current_month.replace(
                year=current_month.year + 1, month=1
            )
        else:
            current_month = current_month.replace(month=current_month.month + 1)

    try:
        for month_id in requested_months:
            month = dialog.locator(f'div[id="{month_id}"]')
            month.wait_for(state="visible", timeout=30000)

            # Unavailable dates are rendered as disabled buttons. Playwright
            # may report those buttons as hidden, even though the calendar is
            # fully populated. Wait for the visible date cells and their
            # vacancy markers instead of waiting for a date button to be
            # enabled/visible.
            page.wait_for_function(
                """({ monthId }) => {
                    const month = document.querySelector(
                        '[role="dialog"] div[id="' + monthId + '"]'
                    );
                    if (!month) return false;

                    const cells = Array.from(
                        month.querySelectorAll('td:not(.KfrTXq_-hidden)')
                    );
                    const populatedCells = cells.filter((cell) => {
                        const button = cell.querySelector('button.KfrTXq_date');
                        const marker = button?.querySelector('.KfrTXq_vacancy');
                        return button && marker
                            && marker.textContent.trim().length > 0;
                    });
                    return populatedCells.length >= 28;
                }""",
                arg={"monthId": month_id},
                timeout=45000,
            )
    except PlaywrightTimeoutError as exc:
        save_calendar_diagnostics(page, room_name, dialog)
        raise RuntimeError(
            f"{room_name}: one or more requested calendar months "
            f"({', '.join(requested_months)}) did not finish loading. "
            "The expected date cells or availability markers did not render. "
            "Diagnostics were saved; no availability alert was sent."
        ) from exc

    seen = set()
    available = set()

    months = dialog.locator("div[id^='2027-']")
    if months.count() == 0:
        save_calendar_diagnostics(page, room_name, dialog)
        raise RuntimeError(f"No 2027 calendar months appeared for {room_name}.")

    for month in months.all():
        month_id = month.get_attribute("id")
        if not month_id or not re.fullmatch(r"2027-\d{2}", month_id):
            continue

        cells = month.locator("td:not(.KfrTXq_-hidden)")
        for cell in cells.all():
            button = cell.locator("button.KfrTXq_date")
            if button.count() == 0:
                continue

            day_text = button.locator("p").first.inner_text().strip()
            if not day_text.isdigit():
                continue

            day = int(day_text)
            iso_date = f"{month_id}-{day:02d}"
            if iso_date not in target_dates():
                continue

            seen.add(iso_date)
            symbol_locator = button.locator(".KfrTXq_vacancy")
            symbol = symbol_locator.inner_text().strip() if symbol_locator.count() else ""

            if not button.is_disabled() and symbol == "✓":
                available.add(iso_date)

    missing = sorted(target_dates() - seen)
    if missing:
        save_calendar_diagnostics(page, room_name, dialog)
        raise RuntimeError(
            f"{room_name}: calendar did not show all requested dates. "
            f"Missing {len(missing)} date(s): {', '.join(missing)}. "
            "No availability alert was sent because the calendar may be incomplete."
        )

    return available


def send_notification(topic, room_dates):
    lines = []
    for room_name, dates in room_dates.items():
        if dates:
            lines.append(f"{room_name}: " + ", ".join(sorted(dates)))

    if not lines:
        return

    message = (
        "New Toyoko Inn availability found for Apr 15–May 22, 2027 "
        "(2 guests, non-smoking):\n\n" + "\n".join(lines)
    )
    response = requests.post(
        f"https://ntfy.sh/{topic}",
        data=message.encode("utf-8"),
        headers={
            "Title": "Toyoko Inn room available",
            "Priority": "high",
            "Tags": "hotel, bell",
        },
        timeout=30,
    )
    response.raise_for_status()
    print("Sent ntfy notification.")


def main():
    # Enforce the user's local Eastern-time window, including EST/EDT changes.
    now_et = datetime.now(ZoneInfo("America/New_York"))
    minutes_after_midnight = now_et.hour * 60 + now_et.minute
    if not 8 * 60 <= minutes_after_midnight <= 23 * 60 + 30:
        print(
            f"Outside monitoring window (8:00 AM–11:30 PM ET). "
            f"Current Eastern time: {now_et:%I:%M %p %Z}. Skipping."
        )
        return

    topic = os.environ.get("NTFY_TOPIC", "").strip()
    if not topic:
        raise RuntimeError(
            "Missing NTFY_TOPIC. Add it under GitHub repository Settings > "
            "Secrets and variables > Actions."
        )

    previous = {}
    if STATE_FILE.exists():
        previous = json.loads(STATE_FILE.read_text(encoding="utf-8"))

    current = {}
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        page = browser.new_page(
            locale="en-US",
            user_agent=(
                "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
            ),
        )
        page.set_default_timeout(30000)

        try:
            for room_name in ROOM_TYPES:
                print(f"Checking {room_name}...")
                current[room_name] = sorted(read_room_availability(page, room_name))
                print(
                    f"{room_name}: {len(current[room_name])} available date(s): "
                    f"{', '.join(current[room_name]) or 'none'}"
                )
        finally:
            browser.close()

    newly_available = {}
    for room_name in ROOM_TYPES:
        old_dates = set(previous.get(room_name, []))
        new_dates = set(current.get(room_name, [])) - old_dates
        if new_dates:
            newly_available[room_name] = new_dates

    if newly_available:
        send_notification(topic, newly_available)
    else:
        print("No newly available dates; no notification sent.")

    STATE_FILE.write_text(
        json.dumps(current, indent=2) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    main()
