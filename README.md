# RFID-Based Smart Bus Ticketing System

**RFID-Based Smart Bus Ticketing and Passenger Management System**

English | [繁體中文](README.zh-TW.md)

Embedded Systems final project (Group 12). A simulated bus ticketing system built on a Raspberry Pi Pico 2 W running MicroPython.
Passengers tap an RFID card to board and alight; the system calculates the fare from the number of stops and the ticket type,
updates the balance and stores every transaction. The bus gives instant feedback through an OLED display, LEDs and a buzzer,
and passengers and staff use web pages served by the Pico itself.

> This is a teaching prototype, not a real e-ticketing or payment system. Card UIDs only identify simulated accounts;
> balances live on the Pico, nothing is written to the physical card, and no real payment service is involved.

## Contents

- [Features](#features)
- [Architecture](#architecture)
- [Hardware](#hardware)
- [Getting started](#getting-started)
- [Usage](#usage)
- [Fares and riding rules](#fares-and-riding-rules)
- [Configuration](#configuration)
- [Project structure](#project-structure)
- [Testing](#testing)
- [Dwell strategy simulator](#dwell-strategy-simulator)
- [API reference](#api-reference)
- [Known limitations](#known-limitations)
- [Team](#team)

## Features

### Core features

| ID | Feature | Description |
| --- | --- | --- |
| F1 | RFID passenger identification | Reads card UIDs (4, 7 or 10 bytes) and maps them to simulated passenger accounts |
| F2 | Boarding and alighting | One-way route with five stops (A→E); each passenger has their own trip state machine recording boarding and alighting stops |
| F3 | Automatic fare calculation | Fare based on the stop difference and ticket type (regular or student) |
| F4 | Balance and transactions | Fare deduction, simulated top-up and transaction history, saved as a JSON snapshot in flash and restored after a reboot |
| F5 | OLED display | Current stop, tap result, fare, remaining balance, bus load and next-stop forecast |
| F6 | Web dashboard | Rider page (balance and trip lookup) and admin page (accounts, transactions, top-up, bus control, statistics) |

### Innovation features

- **Auto-drive**: the bus starts in auto mode. It counts down at each stop, extends the stop whenever someone taps a card, and drives on when the countdown ends. It waits at the last stop; pressing the button there drops everyone off and starts a new run. In auto mode the button means "depart now".
- **Forecast-based dwell time**: using past origin–destination (OD) statistics, the bus predicts how many people will get on and off at the next stop and stays 2 extra seconds per predicted passenger (20 seconds at most). The OLED shows, for example, `NEXT C OFF2 ON1`.
- **Arrival estimates**: learned from actual dwell times; the admin page shows the estimated stop time for each stop.
- **Crowding**: the OLED shows `LOAD 2/3 [##-]`. When the bus is full it shows `BUS FULL`, lights both LEDs and plays a different tone (a warning only; nobody is refused).
- **Operations statistics**: OD heat map, boardings and alightings per stop, fare revenue, peak load and a summary of the last 5 runs, with a one-click reset that leaves balances and transactions untouched.
- **Auto-enrollment of unknown cards**: an unregistered card is enrolled on its first tap (regular ticket, balance 0) and boards right away. Staff can also register a new card on the admin page and choose its ticket type and starting balance.
- **Missed-tap correction**: a trip that was auto-settled at the last stop can be corrected to the real alighting stop on the admin page, refunding the difference (once per trip).
- **Alerts**: unknown cards, insufficient or negative balance, repeated taps and auto-settlements are collected in one list, with shortcuts to top up, register the card or correct the stop.
- **Low-balance reminder**: after a successful tap with a balance under 30, the OLED also shows `LOW BAL (<30)`.
- **Hotspot fallback**: if the phone hotspot cannot be reached for more than 30 seconds, the Pico starts its own Wi-Fi access point (`BUS-R1`) so the admin page keeps working.

## Architecture

```text
 ┌──────────────── Raspberry Pi Pico 2 W (MicroPython, asyncio) ────────────────┐
 │                                                                              │
 │  RC522  ──SPI──► drivers/rfid ───┐                  ┌──► drivers/display ──I2C──► SH1106 OLED
 │  Button ──GPIO─► drivers/feedback┤                  ├──► drivers/feedback ──────► LEDs, buzzer
 │                                  ▼                  │                            │
 │        core/ (trip state machine, fares, auto-drive, forecast, statistics)       │
 │                                  ▲                  │                            │
 │        storage/repository (JSON snapshot, flash)    web/server (asyncio HTTP)    │
 │                                                     │                            │
 └─────────────────────────────────────────────────────┼────────────────────────────┘
                                                       │ Wi-Fi (phone hotspot or fallback AP)
                                     ┌─────────────────┴─────────────────┐
                            Rider page / (phone)               Admin page /admin (laptop)
```

- `core/`, `storage/` and `web/api.py` are pure logic: they never import `machine`, `network` or `framebuf`, so they can be fully tested on a computer. `tests/host/test_layering.py` enforces this rule.
- Card reading, the button, auto-drive and the HTTP server all run as asyncio tasks side by side without blocking each other.
- The RC522 and SH1106 drivers and the HTTP server are written from scratch with no third-party code. The web pages are plain HTML, CSS and JavaScript with no CDN.

## Hardware

| Part | Purpose | Connection |
| --- | --- | --- |
| Raspberry Pi Pico 2 W | Main controller, Wi-Fi, web server | — |
| RC522 RFID reader + MIFARE cards | Passenger card taps | SPI0 (GP2–GP6) |
| SH1106 1.3" OLED (128×64) | On-board display | I2C1 (GP14, GP15) |
| Push button | Next stop / depart / clear bus at the last stop | GP16 (internal pull-up) |
| Green and red LEDs (330 Ω each) | Success / failure lights | GP18, GP19 |
| Passive buzzer module | Tones | GP20 (PWM) |

Every module is powered from the Pico's 3V3(OUT). The full pin table and wiring notes are in [docs/WIRING.md](docs/WIRING.md) (in Chinese).

![Wiring diagram](docs/wiring.svg)

## Getting started

### Requirements

- MicroPython firmware **v1.29.0** for the Pico 2 W (`RPI_PICO2_W`)
- Python 3 and [`mpremote`](https://docs.micropython.org/en/latest/reference/mpremote.html) on your computer (`pip install mpremote`)
- A phone that can share a hotspot (the Pico connects in STA mode)

### Deploy

1. Flash the MicroPython firmware onto the Pico 2 W.
2. Create `firmware/secrets.py` from the template and fill in the hotspot SSID and password and the admin password:
   ```bash
   cp firmware/secrets.example.py firmware/secrets.py
   ```
   `secrets.py` is listed in `.gitignore` and never committed.
3. Copy the **contents** of the `firmware/` folder to the root of the Pico:
   ```bash
   cd firmware
   mpremote fs cp -r config.py main.py secrets.py core storage drivers web lib :
   ```
4. Reboot: `mpremote reset`.

To update only a few files, upload them one at a time, for example `mpremote fs cp firmware/core/transaction.py :core/transaction.py`.
If the board already has a `secrets.py`, there is no need to upload it again.

### Connect

After boot, the last line of the OLED idle screen shows the IP address. Join the same hotspot with a phone or laptop and open:

- Rider page: `http://<IP>/`
- Admin page: `http://<IP>/admin` (asks for the admin password, case-insensitive; `/admin#stats` opens the Statistics tab directly)

If the OLED shows `AP 192.168.4.1`, the Pico has switched to hotspot fallback. Join the Wi-Fi network it creates instead (default `BUS-R1`, password `AP_PASSWORD` from `secrets.py`).

## Usage

### On the bus

| Action | Result |
| --- | --- |
| A passenger who is not on the bus taps | Boards: green LED, success tone, OLED shows the boarding stop and balance |
| A passenger on the bus taps at another stop | Alights: fare is deducted, OLED shows the fare and remaining balance |
| Tapping again at the same stop | No charge, still on board: OLED shows `ALREADY ON BUS`, red LED, failure tone |
| Tapping to board with a negative balance | Boarding refused until the card is topped up |
| Boarding when the bus is full (3 passengers) | Boards as usual, but shows `BUS FULL` with both LEDs on |
| Pressing the button (auto mode) | Departs for the next stop immediately |
| Pressing the button (manual mode) | Moves to the next stop |
| Pressing the button at the last stop | Everyone still on board alights and is charged to the last stop (marked as auto-settled); the bus returns to stop A for a new run |

### Rider page `/`

Route map (current stop, passengers on board, next-stop estimate), fare table, and balance and recent trips looked up by the last 4 digits of the card number.
Transactions settled automatically at the last stop are tagged `auto`.

### Admin page `/admin`

Three tabs:

- **Live operations**: move to the next stop, switch auto/manual, pause, estimated stop times, next-stop forecast and alerts.
- **Passengers & top-up**: all accounts, transaction history, simulated top-up, new-card registration and missed-tap correction.
- **Statistics**: OD heat map, boardings and alightings per stop, fare revenue, peak load, the last 5 runs and a statistics reset.

## Fares and riding rules

| Ticket | First segment (1 stop) | Each extra stop | A→B | A→E |
| --- | ---: | ---: | ---: | ---: |
| Regular | 15 | +5 | 15 | 30 |
| Student | 12 | +4 | 12 | 24 |

Amounts are in New Taiwan dollars (NT$). The student fare is exactly 80% of the regular fare, so every amount is a whole number.

- **Low balance**: a passenger can board as long as the balance is not negative. The fare is always charged on alighting, even if it makes the balance negative; a later top-up pays it back. Boarding is refused while the balance is negative.
- **Last stop**: the bus waits at the last stop and passengers can tap off themselves. Pressing the button drops everyone else off, charges them to the last stop and starts a new run.
- **Transaction history**: the most recent 60 transactions are kept. When the limit is reached, the oldest one is removed and the number of removed transactions is counted.
- **Top-up**: at most NT$1000 per top-up and NT$10000 per balance. Re-sending the same `request_id` tops up only once.

## Configuration

All adjustable rules and numbers live in [`firmware/config.py`](firmware/config.py); change a setting there without touching the core code. Common settings:

| Setting | Default | Description |
| --- | --- | --- |
| `STOP_IDS` | `["A", "B", "C", "D", "E"]` | Stops on the route |
| `FARE_TABLE` | Regular 15 / +5, student 12 / +4 | Fare per ticket type |
| `BUS_CAPACITY` | `3` | Bus capacity (for crowding) |
| `AUTO_MODE_DEFAULT` | `True` | Start in auto-drive mode |
| `AUTO_DWELL_MS` / `AUTO_EXTEND_MS` / `AUTO_MAX_DWELL_MS` | 8 s / 3 s / 20 s | Dwell time, extension per tap, maximum dwell |
| `AUTO_PREDICT_MS_PER_PERSON` | `2000` | Extra milliseconds per predicted passenger; 0 turns forecasting off |
| `ALLOW_NEGATIVE_BALANCE` | `True` | Allow the balance to go negative |
| `LOW_BALANCE_WARN` | `30` | Low-balance reminder threshold |
| `MAX_TRANSACTIONS` | `60` | Number of transactions kept |
| `MAX_PASSENGERS` | `10` | Maximum accounts (including auto-enrolled ones) |
| `AUTO_ENROLL_UNKNOWN` | `True` | Auto-enroll unknown cards |
| `SEED_PASSENGERS` | Three test cards | Initial accounts |
| `AP_FALLBACK_AFTER_MS` | `30000` | How long to wait for the hotspot before starting the fallback AP |

Device data is stored in `/data/state.json` (with a `.bak` backup). The snapshot takes priority over the config file,
so after changing `SEED_PASSENGERS` or `STOP_IDS`, delete `/data/state.json*` on the board for the change to take effect.

### Key design decisions

| Topic | Decision | Reason |
| --- | --- | --- |
| Persistence | Whole-state JSON snapshot, written to a temporary file and then swapped in, with a `.bak` copy | A failed write rolls back, and the backup restores state after power loss |
| 60-transaction limit | Worst-case save on the board (10 accounts) takes at most 442 ms | asyncio pauses while saving, so more records mean slower taps |
| Negative balance | Fares may push the balance below zero; boarding is refused while negative | Passengers are never stuck on the bus for lack of balance; the debt is repaid on top-up |
| Admin access | Closed network plus a shared admin password (`X-Admin-Token` header) | Simple protection for a prototype; admin features are disabled if no password is set |
| Transaction time | Shown as a sequence number, not a clock time | Simpler display; transactions are ordered by number |

## Project structure

```text
firmware/                 # Contents are copied to the root of the Pico
├── main.py               # Startup, asyncio event loop, service wiring
├── config.py             # Pins, route, fares and limits
├── secrets.example.py    # Template for Wi-Fi and admin passwords (copy to secrets.py)
├── core/                 # Pure logic, testable on a computer
│   ├── fare.py           # Fare calculation
│   ├── passenger.py      # UID normalization, accounts
│   ├── station.py        # Route and stops
│   ├── trip.py           # Per-passenger trip state machine
│   ├── transaction.py    # TicketingService: taps, stops, top-up, queries, stats, enrollment, corrections
│   ├── autopilot.py      # Auto-drive: dwell countdown, tap extension, stop-time estimates
│   ├── forecast.py       # Per-stop boarding and alighting forecast from OD statistics
│   ├── enroll.py         # New-card registration mode
│   └── monitor.py        # Alerts
├── storage/repository.py # Saving and restoring the JSON snapshot
├── drivers/              # Hardware drivers and wrappers
│   ├── mfrc522.py        # RC522 SPI driver
│   ├── sh1106.py         # SH1106 OLED driver
│   ├── rfid.py           # Duplicate-read suppression
│   ├── display.py        # OLED screen layouts
│   ├── feedback.py       # LEDs, buzzer, button debouncing
│   └── netpolicy.py      # Hotspot fallback rules
├── web/
│   ├── api.py            # API routes and input validation
│   ├── server.py         # asyncio HTTP server
│   └── static/           # Rider page (index.html, rider.js), admin page (admin.html, admin.js), shared common.js and style.css
└── lib/THIRD_PARTY.md    # Third-party code record (none used)
tests/
├── host/                 # Unit tests for the computer (CPython and MicroPython)
└── hardware/             # On-board test scripts
tools/
├── gen_wiring_svg.py     # Generates docs/wiring.svg
└── sim_dwell.py          # Dwell strategy simulator
docs/
├── WIRING.md             # Pin table and wiring notes
├── wiring.svg            # Wiring diagram
└── sim_dwell.svg         # Simulator results
TECHNICAL_SPEC.md         # Technical specification (in Chinese)
```

## Testing

### Tests on a computer

178 tests cover fares, the trip state machine, top-up de-duplication, snapshot rollback, API validation, auto-drive, forecasting and statistics.
The same tests must pass on both CPython and the MicroPython unix port, to catch problems that only show up on MicroPython.

```bash
pip install pytest
python3 -m pytest tests/host          # CPython
micropython tests/host/run_mp.py      # MicroPython unix port (no pytest needed)
```

### On-board tests

Run each script with `mpremote run <file>`. It interrupts the main program; run `mpremote reset` afterwards to restart it.

| Script | Purpose |
| --- | --- |
| `tests/hardware/i2c_scan.py` | Scan the I2C bus to find the OLED address |
| `tests/hardware/oled_test.py` | Check that the OLED border is complete (tune `OLED_COLUMN_OFFSET`) |
| `tests/hardware/read_uid.py` | Check the RC522 version and read card UIDs |
| `tests/hardware/feedback_test.py` | Test the LEDs, buzzer and button |
| `tests/hardware/stress_transactions.py` | Full transaction-history stress test (runs in a separate `/data_stress` folder that is deleted afterwards) |

### Results

The RC522, OLED, LEDs, buzzer, button, flash storage and recovery after reboot, Wi-Fi and both web pages have been verified on the Pico 2 W,
along with auto-drive, crowding, operations statistics, card auto-enrollment, missed-tap correction and the low-balance reminder.
Stress test with 60 transactions and 10 accounts: each save took at most 442 ms, the snapshot was 12.9 KB, at least 335 KB of RAM stayed free, with 0 failures.

## Dwell strategy simulator

`tools/sim_dwell.py` uses the firmware's own `core/autopilot.py` and `core/forecast.py` to simulate many runs on a computer.
It compares four strategies (fixed 8 s stop, fixed 20 s stop, tap extension, tap extension plus forecast) by missed boardings, missed taps and dwell time. Only the Python 3 standard library is needed:

```bash
python3 tools/sim_dwell.py --svg docs/sim_dwell.svg
```

The passenger model (boardings per stop, destinations, time to walk to the reader) uses assumed values at the top of the file, so the results are only meaningful for comparing strategies with each other.

![Dwell strategy simulation results](docs/sim_dwell.svg)

### Forecast method

For each passenger on board who boarded at stop b, the chance of getting off at stop s is the share of riders from b still on board at s who got off there:
`od[b][s] / (od[b][s] + od[b][s+1] + …)`. The sum over all passengers is the predicted number of alightings at s. If a boarding stop has no data yet, the remaining stops are treated as equally likely.
Predicted boardings are the total boardings at that stop divided by the number of completed runs. Only trips where passengers tapped off themselves (`od`) are used, not auto-settled ones (`od_auto`).
The forecast only sets the initial dwell time at arrival; taps still extend the stop as usual.

## API reference

Admin endpoints require the `X-Admin-Token` header (the admin password).

| Method | Path | Access | Description |
| --- | --- | --- | --- |
| GET | `/` | Public | Rider page |
| GET | `/admin` | Page public, data needs password | Admin page |
| GET | `/api/status` | Public | Route, current stop, run number, passengers on board, auto-drive state, next-stop forecast (`forecast_next`) |
| GET | `/api/fares` | Public | Stops and fare table |
| GET | `/api/card?last4=XXXX` | Public | Balance, status and last 10 transactions by the last 4 digits of the card number |
| GET | `/api/passengers` | Admin | Accounts, ticket type, balance, trip status (UID shows only the last 4 digits) |
| GET | `/api/transactions?limit=20` | Admin | Latest transactions, newest first, up to 50 |
| POST | `/api/topup` | Admin | Simulated top-up |
| GET | `/api/stats` | Admin | Statistics: OD matrices (`od`, `od_auto`), boardings and alightings per stop, revenue, runs, peak load |
| POST | `/api/stats/reset` | Admin | Reset statistics (balances and transactions are not affected) |
| POST | `/api/enroll` | Admin | Start a 30-second registration window: `{"type", "balance"}`; add `"use_last_unknown": true` to register the unknown card tapped within the last 60 seconds |
| POST | `/api/enroll/cancel` | Admin | Cancel registration mode |
| GET | `/api/corrections` | Admin | Last 10 auto-settled trips with the stops they can be corrected to and the refund amounts |
| POST | `/api/corrections` | Admin | Missed-tap correction: `{"trip_id", "stop_index"}`; refunds the difference (`REFUND` transaction), once per trip |
| POST | `/api/auto` | Admin | Auto-drive control: `{"mode": "auto"\|"manual"}` or `{"paused": true\|false}` |
| POST | `/api/station/advance` | Admin | Move to the next stop from the web (same as one button press); optional `{"expect_index", "expect_run"}` prevents a resent request from skipping a stop (mismatch returns 409 `STALE_STATE`) |
| GET | `/api/alerts` | Admin | Alerts: count per result code and the latest 20 alerts (RAM only) |
| POST | `/api/alerts/clear` | Admin | Clear alerts |

Example top-up request:

```json
{"passenger_id": "P001", "amount": 100, "request_id": "demo-topup-001"}
```

Re-sending the same `request_id` with the same body tops up only once and returns the original result (`"duplicate": true`); a different body returns 409 `REQUEST_ID_CONFLICT`.

Transaction types (`amount` is always the change in balance):

| Type | Meaning | Amount |
| --- | --- | --- |
| `BOARD` | Boarding | 0 |
| `ALIGHT` | Alighting (`"auto": true` when auto-settled at the last stop) | 0 |
| `FARE` | Fare charged (`"auto": true` when auto-settled at the last stop) | Negative |
| `TOPUP` | Top-up | Positive |
| `ENROLL` | New account | Starting balance |
| `REFUND` | Missed-tap correction refund | Positive |

## Known limitations

- Power loss at an arbitrary moment (in the middle of a snapshot write) has not been deliberately tested; recovery relies on the temporary-file swap and the `.bak` backup.
- Forecast-based dwell time passes the computer tests and the simulator, but its accuracy has not been measured on real runs.
- The fallback access point has been verified from a laptop opening the admin page; phone connections have not been verified.
- Every tap rewrites the whole snapshot and other tasks pause briefly while it saves, which is why only 60 transactions are kept.
- The admin password is sent over plain HTTP, so the system is only suitable for demos on a closed network.

## Team

Group 12, Embedded Systems final project.

| Member | Contributions |
| --- | --- |
| Member A | System design and firmware |
| Member B | Hardware, web pages and demo video |
| Member C | Innovation features and simulation |
