# Multi-Provider Ticket Watcher

Watch event pages across **Thai Ticket Major, Ticketmaster, Live Nation, AXS,
SeatGeek and any other site**. The watcher polls pages politely, detects
on-sale / sold-out / cancelled status changes, and alerts you loudly the moment
something changes — so you can open the page and buy before everyone else.

**The watcher monitors and alerts only.** Completing the purchase is always
you, in your browser, at human speed. This is deliberate: automated purchasing
violates Ticketmaster/LiveNation's terms (orders get cancelled, accounts get
banned) and their event pages detect and block automation aggressively. Being
*alerted first* is where the real advantage is.

---

## Quick Start

```bash
./watch.sh                 # first run creates watch.yaml from the template
# edit watch.yaml with your event URLs
./watch.sh                 # start watching
./watch.sh --once          # single check of all targets, status table
```

Or directly: `python3 -m src.watching --config watch.yaml`

---

## How Detection Works

Three layers, most-trusted first. The first layer that fires wins:

1. **JSON-LD structured data** — `Event.offers.availability` (`InStock`,
   `SoldOut`) and `eventStatus` (cancelled/postponed)
2. **Embedded JSON fields** — `"saleStatus":"onsale"`, `"availability":...`,
   `"isSoldOut":true`
3. **Keywords** — provider-aware patterns in English and Thai
   ("Buy Tickets", "Sold Out", "ซื้อบัตร", "บัตรหมด", "coming soon", ...)

Statuses: `on_sale`, `sold_out`, `sale_ended`, `not_on_sale`, `cancelled`,
`unknown`, `blocked`, `error`. You are alerted on *transitions* into alertable
states, and the alert tells you **which signal** fired, so you can judge
trustworthiness yourself.

`blocked` means the provider served a bot-challenge page instead of content —
you are told honestly rather than being told "sold out".

## Resilience Design

| Mechanism | Purpose |
|---|---|
| Fetch chain: polite HTTP → real-browser render | Fast when possible; a real browser handles JS-only pages |
| Engine `auto` mode (Chromium → WebKit retry) | Some CDN edges (e.g. Akamai) treat the two engines differently; verified live on Thai Ticket Major |
| Host throttle + jittered intervals | Reads spaced out per host; behaves like a human checking in |
| Exponential backoff on errors | A failing source is polled less, not hammered |
| Blocked is a status, not a failure | You're alerted when a source becomes unreadable |
| Atomic state file | Crash-safe; restarts don't re-spam old alerts |
| Pre-sale countdowns | Alerts at T-30/T-5/T-0 min before your configured `sale_datetime` — works even if the page itself can't be read |
| Re-alert while ON SALE | Every N minutes (configurable) until you act |

## Alerts

Console (always) + any of:

```yaml
alerts:
  sound:   {enabled: true}          # custom file via `file:` key, else macOS system sound
  desktop: {enabled: true}          # macOS notification center
  telegram:
    enabled: true
    bot_token: "123:ABC"            # from @BotFather
    chat_id: "your chat id"
  webhook: {enabled: false, url: "https://your-endpoint"}
```

Per-target override: `alerts: [sound, desktop]` on a target.

## Configuration Reference (`watch.yaml`)

```yaml
watch_interval: 120    # seconds between polls per target (default 120)
jitter: 0.25           # +/- randomness added to each interval
realert_minutes: 10    # re-alert cadence while ON SALE persists (0 = off)
state_file: data/watcher_state.json
log_level: INFO        # data/watcher.log also written

behavior:
  browser_engine: auto        # chromium | webkit | auto
  browser_fallback: true      # render in a browser when HTTP is blocked/empty
  host_gap_seconds: 15        # min gap between requests to the same host

targets:
  - name: "My show"
    url: https://www.thaiticketmajor.com/concert/xyz.html
    sale_datetime: "2026-10-01T10:00:00"   # enables countdown alerts
    interval: 30                            # optional per-target override
```

Provider defaults are auto-detected from the domain (e.g. AXS and SeatGeek go
straight to browser render because their edges challenge plain HTTP clients).

## Known Honest Limitations

- **Ticketmaster event pages** are gated even against real headless browsers
  (verified: HTTP 401/403). TM artist/home pages render fine. You'll get
  `blocked` alerts honestly when a specific page is gated.
- **LiveNation listing pages** render as a JS shell with no readable CTAs from
  some environments; specific event pages generally render fully.
- Watcher coverage is best-effort by design — the pre-sale countdown alert is
  your guaranteed slot: configure `sale_datetime` and you'll be alerted at
  T-30/T-5/T-0 even if every provider page blocks all automated reads.

## Testing

```bash
python3 -m pytest        # 45 offline tests: detection, fetch chain, scheduler,
                         # alerts, state, regression tests for fixed bugs
```

Legacy interactive browser tests (open real browsers, need a display):
`python3 test_bot.py`, `python3 test_integration.py`.
