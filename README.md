# Toyoko Inn availability monitor

Checks the **Economy Double** and **Double** room calendars separately for Toyoko Inn hotel `00291`.

- Dates: April 15 through May 22, 2027 (inclusive)
- Occupancy: 2 guests
- Smoking preference: non-smoking
- Schedule: every 10 minutes (GitHub Actions schedule; best effort)
- Notifications: ntfy push notifications when a date becomes newly available

## 1. Create an ntfy topic

1. Install the ntfy app on your phone, or open https://ntfy.sh/ in a browser.
2. Choose a long, hard-to-guess topic name. Do not reuse a password or a topic used for anything sensitive.
3. Subscribe to that exact topic in the app.

**Privacy note:** topics on the public ntfy.sh service are not private accounts. Anyone who knows the topic name may be able to read messages or publish to it. Use a long random name and do not put it in this public repository. Notifications contain only the room type and available dates.

## 2. Add the topic as a GitHub Actions secret

In this repository:

1. Open **Settings**.
2. Select **Secrets and variables → Actions**.
3. Click **New repository secret**.
4. Set the name to `NTFY_TOPIC`.
5. Paste the exact topic name you subscribed to, then save.

The topic is kept in GitHub Secrets and is not written into the source files.

## 3. Enable and start the monitor

1. Open the **Actions** tab in this repository.
2. If GitHub asks, enable workflows.
3. Select **Toyoko Inn availability monitor**.
4. Click **Run workflow** to start the first check.

The first successful run establishes the baseline and sends a notification for any dates that are already available. Later runs notify only when a date changes from unavailable to available. If a date becomes unavailable and later opens again, it can trigger another notification.

## Important notes

- The monitor checks both room types independently.
- It stops with an error rather than sending an availability alert if the calendar does not expose every requested date.
- GitHub-hosted public-repository runners are generally free for standard runners, but scheduled runs are best-effort: GitHub may delay or drop a run during periods of high load. This is not a guaranteed exact 10-minute alarm.
- The source code in this repository is public. Do not add passwords, private booking details, or notification topic values to source files.
- The monitor only reports availability; it does not make a reservation.
