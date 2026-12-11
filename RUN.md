# How to Run the Bot

Two ways to run:

- **`./auto.sh` — one-command automation (recommended for sale day).** Logs in from `.env`, waits for the sale, and auto-clicks Buy / "Join the queue" / queue buttons until ticket selection. **Stops before payment — you pay** in the opened browser.
- `./run.sh` — interactive mode, guided prompts.
- `./watch.sh` — monitoring-only watcher: alerts but never clicks.

---

## One-Command Automation

```bash
./auto.sh                      # pick an event from watch.yaml
./auto.sh --url https://www.thaiticketmajor.com/concert/xxx.html --tickets 2 \
          --sale 2026-12-20T10:00:00+07:00 --zones "VIP A" --max-price 3500
```

Requirements: `.env` with `TTM_USERNAME` / `TTM_PASSWORD`. With `--sale` the bot
pre-positions on the event page and starts rapid polling 30s before open; without
it, it monitors continuously from launch. Add `--dry-run` to print the resolved
config without opening a browser.

---

## Interactive Mode

```bash
./run.sh
```

Or directly with Python:

```bash
python3 src/main.py
```

---

## How It Works

The bot will guide you through these steps:

### 1. Login
```
------------------------------------------------------------
Login
------------------------------------------------------------
Username/Email: your_email@example.com
Password: ********
Phone (optional): 08xxxxxxxxx
```

### 2. Find Your Event
```
------------------------------------------------------------
Find Event
------------------------------------------------------------
1. Browse/Search Events
2. Enter Event URL directly

Enter choice (1 or 2):
```

**Option 1 - Browse/Search Events:**
```
------------------------------------------------------------
Event Discovery
------------------------------------------------------------
1. Browse Concerts
2. Browse Theater
3. Search for Event
4. Enter Event URL directly
0. Back to main menu

Enter choice: 3
Enter search term (e.g., BTS, BigBang): BTS
```

**Option 2 - Direct URL:**
If you already know the event URL, paste it directly:
```
Enter event URL: https://www.thaiticketmajor.com/concert/bts.html
```

### 3. Confirm Event Details
```
  Title: BTS Concert 2025
  Date: 2025-08-15
  Price: ฿3,000 - ฿15,000
  Status: available

Is this the correct event? (y/n): y
```

### 4. Ticket Preferences
```
------------------------------------------------------------
Ticket Preferences
------------------------------------------------------------
Number of tickets (default 2): 2
Preferred zones (space-separated, e.g., VIP A B): VIP A
Maximum price per ticket (press Enter to skip): 10000
```

The bot will try zones in order: **VIP first, then A, then B** until it finds available tickets within your price limit.

### 5. Confirm & Purchase
```
------------------------------------------------------------
Configuration Summary
------------------------------------------------------------
  Event: BTS Concert 2025
  Tickets: 2
  Preferred zones: VIP, A
  Max price: 10000 THB

Proceed with purchase? (y/n): y
```

The bot will then:
- Wait for the sale to open
- Enter the queue (if applicable)
- Select tickets based on your preferences
- Proceed to checkout
- Wait for your confirmation before payment

---

## Tips

- **Search by artist name**: Use the search feature to find events by "BTS", "BigBang", "Taylor Swift", etc.
- **Zone priority**: List zones in your preferred order (e.g., `VIP A B` means try VIP first, then A, then B)
- **Max price**: Set a maximum price to avoid expensive tickets
- **Early login**: Log in before the sale time for faster access
- **Keep browser open**: The bot will show the purchase process in a browser window

---

## Event Status Guide

| Status | Meaning |
|-------|---------|
| `available` | Tickets are on sale now |
| `sold-out` | No tickets available |
| `unknown` | Status couldn't be detected |
| `coming-soon` | Sale not started yet |
