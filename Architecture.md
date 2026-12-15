# 🏗️ ChillSip — Architecture

This document describes how ChillSip is built: the tech stack, the main components, and how they work together on a single Raspberry Pi 3.

---

## 1. Tech Stack

| Layer | Technology | Why |
|---|---|---|
| **Frontend** | **HTML5 + CSS3 + JavaScript** (vanilla JS, no framework) | Simple single-page UI, no build step, light enough for the Pi 3 |
| **Backend** | **Python 3 + Flask** | Python ships with Raspberry Pi OS; Flask is small and easy to learn |
| **Database** | **SQLite** (Python `sqlite3`) | Single file, no database server process, almost no RAM; keeps working without internet |
| **Hardware control** | **gpiozero** | Standard Raspberry Pi GPIO library, preinstalled on Raspberry Pi OS |
| **QR code** | **qrcode + Pillow** | Generates a PromptPay QR code for the exact amount, offline and free |
| **Display** | **Chromium (kiosk mode)** on a monitor + mouse | Full-screen browser on the Pi; customers cannot leave the page |
| **Service manager** | **systemd** | Starts the server on boot and restarts it if it crashes |
| **Logging** | Python **`logging`** + **journald**, and SQLite event logs | System logs for developers, event history for the shop owner |
| **Receipts and alerts** | **Telegram Bot API** (Python `urllib`) | Free, no extra library; receipts for customers and stock alerts for the owner, on their own phones |
| **Remote access** | **Tailscale** | Secure SSH / back-office access from anywhere, no router setup |
| **Version control** | **Git + GitHub** | Share code within the group and deploy to the Pi with `git pull` |

### Summary

> **Frontend:** HTML5, CSS3, Vanilla JavaScript · **Backend:** Python 3, Flask · **Database:** SQLite ·
> **Hardware:** Raspberry Pi 3, gpiozero · **Deployment:** systemd, Tailscale

---

## 2. System Architecture

Everything runs on **one Raspberry Pi 3**.

```mermaid
flowchart TB
    subgraph CS[Customer side]
        M[Monitor + mouse]
    end

    subgraph Pi[Raspberry Pi 3 — Raspberry Pi OS]
        C[Chromium kiosk<br/>HTML + CSS + JS]
        F[Flask server<br/>Python]
        DB[(SQLite<br/>database file)]
        G[gpiozero<br/>GPIO]
        J[journald<br/>system logs]
    end

    subgraph HW[Hardware]
        R[Relay module]
        L[12V solenoid lock]
        S[Reed switch<br/>door sensor]
    end

    P[Payment check<br/>component]
    O[Shop owner<br/>phone / laptop]
    T[Telegram<br/>customer's and owner's phones]

    M --- C
    C -- HTTP / JSON --> F
    F --> DB
    F --> G
    F --> J
    G --> R --> L
    S --> G
    P -- payment confirmed --> F
    O -- Tailscale --> F
    F <-- receipts, alerts --> T
```

### Components

| Component | Responsibility |
|---|---|
| **Drink-selection page** (frontend) | Shows drinks, `−` / `+` buttons, cart, total, 10-bottle limit, sold-out items, QR code, countdown, and result screens |
| **Back-office page** (frontend) | Lets the shop owner manage drinks, stock, sales, late payments, and settings |
| **Flask server** (backend) | Serves the pages, provides the JSON API, validates orders, handles order status and expiry, reduces stock, triggers the lock |
| **SQLite database** | Stores drinks, orders, order items, settings, admins, the owners' Telegram chats, and event logs |
| **Lock controller** | Uses gpiozero to switch the relay (unlock / lock) and read the door sensor |
| **Telegram bot** | Sends a receipt to a customer who scans the QR code on the paid bill and presses Start. Tells the shop owners which drinks left the fridge and how many are left; owners connect by scanning a QR code in the back-office. Runs in its own threads, so a slow or missing connection never delays the sale or the door |
| **Payment check** | Confirms that a PromptPay payment was received and notifies the server *(method to be decided)* |

---

## 3. Communication

The browser never touches the hardware directly. It only talks to the Flask server, and only the server can unlock the door — after a confirmed payment.

### Proposed API

| Method | Endpoint | Used by | Purpose |
|---|---|---|---|
| `GET` | `/api/drinks` | Drink-selection page | List visible drinks with price and stock |
| `POST` | `/api/orders` | Drink-selection page | Create an order (checks stock and the 10-bottle limit), returns the QR code |
| `GET` | `/api/orders/<id>` | Drink-selection page | Poll the order status |
| `GET` | `/api/orders/<id>/receipt-qr.png` | Drink-selection page | QR code on the paid bill that opens the shop's Telegram bot |
| `POST` | `/api/orders/<id>/cancel` | Drink-selection page | Cancel an order |
| `GET` | `/api/orders?status=pending` | Payment check | Find the order waiting for payment |
| `POST` | `/api/orders/<id>/paid` | Payment check | Report a payment → unlock + reduce stock |
| — | `/api/admin/...` | Back-office | Manage drinks, stock, sales, and settings |

### Payment and Unlock Sequence

```mermaid
sequenceDiagram
    actor Customer
    participant UI as Drink-selection page
    participant API as Flask server
    participant DB as SQLite
    participant Pay as Payment check
    participant Lock as Lock controller
    participant Bot as Telegram bot

    Customer->>UI: Select drinks, click Pay
    UI->>API: POST /api/orders
    API->>DB: Check stock, save order (pending)
    API-->>UI: Order ID + QR code + expiry time
    UI-->>Customer: Show QR and countdown
    Customer->>Pay: Scan QR and pay
    Pay->>API: POST /api/orders/{id}/paid
    API->>DB: Mark paid, reduce stock
    API->>Lock: unlock()
    UI->>API: GET /api/orders/{id} (polling)
    API-->>UI: status = paid
    UI-->>Customer: "Door unlocked" + bill with a receipt QR
    Lock-->>API: Door closed → lock()
    opt Customer wants a receipt
        Customer->>Bot: Scan the QR, press Start
        Bot-->>Customer: Receipt in Telegram
    end
```

---

## 4. Database

SQLite file stored on the Pi.

```mermaid
erDiagram
    drinks ||--o{ order_items : "ordered as"
    orders ||--|{ order_items : contains

    drinks {
        int id PK
        text name
        int size_ml
        int price
        text image_url
        int stock
        bool is_active
        int sort_order
    }
    orders {
        int id PK
        int total
        text status
        datetime created_at
        datetime expires_at
        datetime paid_at
        datetime late_resolved_at
    }
    order_items {
        int id PK
        int order_id FK
        int drink_id FK
        int quantity
        int unit_price
    }
    settings {
        text key PK
        text value
    }
    admins {
        int id PK
        text username
        text password_hash
    }
    telegram_owners {
        int id PK
        int chat_id
        text name
        datetime added_at
    }
```

| Rule | Where it is enforced |
|---|---|
| Max **10 bottles** per order | Frontend + server (+ database) |
| Stock can never go below 0 | Database constraint |
| Price must be greater than 0 | Database constraint |
| `status` ∈ `pending`, `paid`, `cancelled`, `expired`, `paid_late` | Database constraint |
| `unit_price` stores the price **at the time of purchase** | Old sales do not change if the price is edited later |
| Drinks are **hidden** (`is_active = 0`) instead of deleted | Sales history stays intact |
| Prices are whole Thai baht (integer) | Avoids floating-point rounding errors |

Default settings: `payment_timeout = 300` (seconds), `max_items_per_order = 10`.

---

## 5. Hardware

| Part | Connection | Controlled by |
|---|---|---|
| Raspberry Pi 3 | — | Runs everything |
| Monitor | HDMI (HDMI-to-VGA adapter for VGA monitors) | Chromium kiosk |
| Mouse | USB | Customer input |
| Relay module (5V, 1 channel) | GPIO output | `gpiozero.OutputDevice` |
| 12V solenoid lock + 12V adapter | Through the relay | Relay |
| Reed switch (door sensor) | GPIO input | `gpiozero.Button` |

> ⚠️ Raspberry Pi GPIO pins are **3.3V** and cannot power a 12V lock directly. The lock must always be switched through the relay.
> The account that runs the server must be in the **`gpio`** group to access the pins.

---

## 6. Deployment

Development happens on a laptop; the Pi pulls the code from GitHub. Docker is **not** used, because the Pi 3 runs a 32-bit OS (armv7l) and has only 1 GB of RAM.

```
Laptop (develop + test) ──git push──▶ GitHub ──git pull──▶ Raspberry Pi 3 (run)
```

| Step | Command |
|---|---|
| First setup on the Pi | `git clone` → `python3 -m venv .venv` → `pip install -r requirements.txt` |
| Update | `git pull` → `sudo systemctl restart chillsip` |
| Start on boot | systemd service `chillsip.service` |
| Customer screen | Chromium in kiosk mode, started automatically on login |
| View logs | `journalctl -u chillsip -f` |

### Performance on the Pi 3

| Part | Approx. RAM |
|---|---|
| Flask server | ~30–60 MB |
| SQLite | ~0 (no server process) |
| Chromium kiosk | Several hundred MB — the heaviest part |

To keep the UI smooth: small product images (~300 × 300 px), one Thai font, no heavy animations, and run Flask with a production server (e.g. waitress) instead of debug mode.

---

## 7. Network

- The kiosk screen and the server run on the same Pi, so selling does **not** depend on Wi-Fi.
- **Tailscale** is used for remote SSH and back-office access.
- Telegram receipts and alerts need internet. Without it the bill has no receipt QR code and the owner gets no message, but the sale and the door work as usual.
- ⚠️ The university Wi-Fi blocks Tailscale. Use a phone hotspot or home Wi-Fi for remote access.

---

## 8. Logging

| Type | Tool | Audience | Example |
|---|---|---|---|
| System log | Python `logging` → journald | Developers | Errors, server start/stop, unlock failures |
| Event log | SQLite table | Shop owner | Paid → unlock → door open → door closed → lock |

---

## 9. Related OS Concepts

| OS concept | Where it appears in ChillSip |
|---|---|
| Processes and services | Flask server runs as a systemd service |
| Concurrency and locking | Two orders at once must not make the stock negative; SQLite file locking |
| Timers and scheduling | 5-minute payment expiry, automatic relock |
| Threads | Relock timer, GPIO callbacks, and the Telegram bot run outside the request threads |
| I/O and device access | GPIO through Linux device files (`/dev/gpiochip*`) |
| Users and permissions | Separate user accounts on the Pi, `gpio` group |
| Networking | HTTP between browser and server, Tailscale VPN |
| Logging | journald system logs |
