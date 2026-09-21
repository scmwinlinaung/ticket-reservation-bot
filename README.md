# Thai Ticket Major Bot + Multi-Provider Watcher

Two tools in one project:

1. **Multi-Provider Ticket Watcher** (recommended) — watches event pages across
   Thai Ticket Major, Ticketmaster, Live Nation, AXS, SeatGeek and any other
   site, and alerts you loudly the moment tickets go on sale, sell out, or a
   page becomes blocked. See [WATCHER.md](WATCHER.md).
2. **Thai Ticket Major purchase bot** — automates the TTM purchase flow up to
   payment (which stays manual).

---

## Quick Start

### Watcher (multi-provider)

```bash
./watch.sh          # creates watch.yaml on first run, then edit it
```

### TTM purchase bot

```bash
./run.sh
```

That's it! The bot will guide you through everything.

---

## Features

- **Interactive Mode** - No config files needed, just follow the prompts
- **Auto-login** with session persistence
- **Event Search** - Browse concerts or search for BTS, BigBang, etc.
- **Queue monitoring** with position tracking
- **Automatic ticket selection** based on your preferences
- **Anti-bot bypass** using stealth techniques
- **Screenshot debugging** at each step

---

## Installation

```bash
# Install dependencies
pip install -r requirements.txt

# Install Playwright browsers
python3 -m playwright install webkit chromium
```

---

## How It Works

When you run `./run.sh`, the bot will walk you through:

### 1. Login
Enter your Thai Ticket Major credentials.

### 2. Find Your Event
- **Option 1:** Browse/Concerts or search for "BTS", "BigBang", etc.
- **Option 2:** Paste the event URL directly if you have it.

### 3. Confirm Event
Review the event details (date, price, status).

### 4. Set Preferences
- Number of tickets
- Preferred zones (VIP, A, B...)
- Maximum price

### 5. Purchase
The bot handles the queue, selects tickets, and waits for your confirmation before payment.

---

## Example Session

```
============================================================
              THAI TICKET MAJOR BOT
============================================================

Initializing browser...
✓ Browser initialized

------------------------------------------------------------
Login
------------------------------------------------------------
Username/Email: user@example.com
Password: ********

Logging in...
✓ Logged in successfully

------------------------------------------------------------
Find Event
------------------------------------------------------------
1. Browse/Search Events
2. Enter Event URL directly

Enter choice (1 or 2): 1

------------------------------------------------------------
Event Discovery
------------------------------------------------------------
1. Browse Concerts
2. Browse Theater
3. Search for Event

Enter choice: 3
Enter search term (e.g., BTS, BigBang): BTS

Searching for: BTS
Found 3 events:
1. BTS World Tour 2025
   Status: available
   Price: ฿3,000 - ฿15,000

Enter event number: 1

------------------------------------------------------------
Ticket Preferences
------------------------------------------------------------
Number of tickets (default 2): 2
Preferred zones: VIP A
Maximum price: 10000

Proceed with purchase? (y/n): y

[Purchasing Tickets...]
```

---

## Tips

| Tip | Description |
|-----|-------------|
| **Early login** | Log in before sale time for faster access |
| **Zone priority** | List zones in order: `VIP A B` tries VIP first |
| **Search** | Use artist name to find events quickly |
| **Max price** | Set a limit to avoid expensive tickets |

---

## Running Tests

```bash
python3 -m pytest        # 45 offline unit tests (watcher + regressions)
python3 test_integration.py   # legacy: live TTM browser test (interactive)
```

---

## Project Structure

```
ticket-reservation-bot/
├── src/
│   ├── main.py       # Interactive entry point
│   ├── bot.py        # Main orchestration
│   ├── auth.py       # Login handler
│   ├── queue.py      # Queue monitoring
│   ├── selector.py   # Ticket selection
│   ├── checkout.py   # Purchase completion
│   └── discovery.py  # Event search/browse
├── data/
│   └── screenshots/  # Debug screenshots
├── run.sh            # Run this to start
└── requirements.txt
```

---

## Troubleshooting

**Login issues?**
- Delete `data/cookies.json` and try again

**Queue not detected?**
- Check `data/screenshots/` for debugging

**Selectors outdated?**
- The site may have changed - update selectors in `src/`

---

## Security Notes

- Never commit credentials to version control
- Screenshots may contain sensitive information
- Use at your own risk - automation may violate site ToS

---

## License

For educational purposes only. Use responsibly and at your own risk.
