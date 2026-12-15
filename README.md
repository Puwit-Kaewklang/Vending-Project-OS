# 🧊 ChillSip — Smart Self-Pay Fridge using Raspberry Pi

> Operating Systems course · Group project · Scale model

ChillSip turns an ordinary drinks fridge in a small corner shop into a **self-service, self-pay fridge**.
Customers choose their drinks on a screen, pay by scanning a **PromptPay QR code**, and the fridge door
**unlocks automatically** once the payment is confirmed. No shop staff is needed at the fridge.

---

## 1. Project Overview

### Problem

In a small shop, the owner has to stay near the fridge to take payment for every drink.
This ties up the owner's time and makes it hard to sell when they are busy or away.

### Solution

A low-cost controller built on a **Raspberry Pi 3** is added to the fridge:

- A **monitor and mouse** show a drink-selection page where the customer picks drinks and sees the total.
- The system generates a **PromptPay QR code** for the exact amount.
- When the payment is confirmed, the Pi drives a **relay** that releases an **electronic door lock**.
- A **door sensor** detects when the door is closed again, and the door relocks.
- The shop owner can manage the drink list, prices, and stock from a **back-office page**.

### Scope

| Item | Decision |
|---|---|
| Build | **Scale model** (not a real refrigerator) |
| Hardware on hand | **1 × Raspberry Pi 3**, lowest possible budget |
| Customer display | **Monitor + mouse** connected to the Pi (no touchscreen, no tablet) |
| Payment | **PromptPay QR** scan |
| Items per order | Multiple drinks and multiple bottles, **maximum 10 bottles per order**, never more than the stock left |
| Payment window | **5 minutes** (warning when 1 minute is left; the customer can cancel at any time) |
| Item verification | **Not checked** — the system does not verify that the customer takes exactly what they paid for |
| Drink data | **Mock-up data**; it does not have to match the bottles in the model |

### Main Features

- Drink-selection page with product cards, `−` / `+` quantity buttons, a live cart, and the total price
- "Sold out" display for drinks with no stock
- Dynamic PromptPay QR code with a countdown timer
- Automatic door unlock after a confirmed payment, and automatic relock
- Back-office for drinks, prices, stock, sales, and shop settings
- Optional receipt by Telegram: the customer scans a QR code on the paid bill
- Telegram alerts for the shop owner: which drinks just left the fridge, how many bottles are left, and today's total
- System and event logs for troubleshooting and auditing

---

## 2. System Flow

### 2.1 Customer Flow

```mermaid
flowchart TD
    A([Customer arrives]) --> B[Select drinks on the screen<br/>max 10 bottles, within stock]
    B --> C{Click 'Pay'}
    C --> D[Server creates an order<br/>status = pending]
    D --> E[Screen shows PromptPay QR<br/>+ 5-minute countdown]
    E --> F{What happens?}
    F -->|Payment confirmed in time| G[Order = paid<br/>stock is reduced]
    G --> H[Pi unlocks the door]
    H --> I[Customer takes drinks]
    I --> J[Door sensor: door closed]
    J --> K[Pi locks the door]
    K --> L([Screen returns to the start page])
    F -->|Customer clicks Cancel| M[Order = cancelled]
    M --> L
    F -->|5 minutes pass| N[Order = expired<br/>'Contact the shop owner if you already paid']
    N --> L
```

### 2.2 Step by Step

1. **Select** — The customer chooses drinks and quantities. The page blocks more than 10 bottles per order and more than the stock left.
2. **Order** — When the customer clicks **Pay**, the screen sends the cart to the server. The server checks the stock again, saves the order as `pending`, and sets an expiry time (created time + 5 minutes).
3. **Pay** — The screen shows a PromptPay QR code for the exact total and a countdown. The countdown turns orange when 1 minute is left.
4. **Confirm** — The payment-checking component tells the server that the order has been paid.
5. **Unlock** — If the payment arrives before the expiry time, the server marks the order `paid`, reduces the stock, and immediately triggers the door unlock.
6. **Take drinks** — The screen shows "Door unlocked, please take your drinks" and the bill. A customer who wants a receipt scans the QR code on the bill and gets it in Telegram.
7. **Relock** — When the door sensor reports that the door is closed (or after a timeout), the door locks again and the screen returns to the start page.

### 2.3 Order Status

```mermaid
stateDiagram-v2
    [*] --> pending: Customer clicks Pay
    pending --> paid: Payment confirmed before expiry
    pending --> cancelled: Customer clicks Cancel
    pending --> expired: 5 minutes pass
    expired --> paid_late: Payment arrives after expiry
    paid --> [*]: Door unlocked, stock reduced
    cancelled --> [*]
    paid_late --> [*]: Shop owner resolves it in the back-office
```

| Status | Meaning | Unlock door | Reduce stock |
|---|---|---|---|
| `pending` | Waiting for payment | ❌ | ❌ |
| `paid` | Paid on time | ✅ | ✅ |
| `cancelled` | Cancelled by the customer | ❌ | ❌ |
| `expired` | No payment within 5 minutes | ❌ | ❌ |
| `paid_late` | Payment arrived after expiry | ❌ | ❌ |

### 2.4 Special Cases

| Case | Handling |
|---|---|
| A drink sells out while the customer is choosing | The server rechecks stock when the order is created and rejects it if the stock is not enough |
| The same payment is reported twice | The door is unlocked only once per order |
| **Late payment** (after 5 minutes) | The door is **not** unlocked, because another customer may already be at the fridge. The order is saved as `paid_late` and shown in the back-office so the owner can refund or help the customer *(proposed — to be confirmed by the group)* |
| No one touches the screen for a while | The cart is cleared and the start page is shown |

### 2.5 Shop Owner Flow

```mermaid
flowchart LR
    O([Shop owner]) --> L[Log in to the back-office]
    L --> D[Add / edit / hide drinks]
    L --> S[Restock]
    L --> R[View sales and orders]
    L --> P[Resolve late payments]
    L --> T[Shop settings<br/>PromptPay ID, payment time, max bottles, Telegram alerts]
```

---

## 3. Documentation

- [Architecture.md](Architecture.md) — system architecture and tech stack
- [backend/README.md](backend/README.md) — how to run, test and deploy the backend
- [frontend/API.md](frontend/API.md) — API used by the web pages

## 4. Open Items

These points still need to be agreed by the group:

- [x] How a payment is verified — the shop owner presses **Confirm payment** in the back-office (an external checker can later call `POST /api/orders/<id>/paid` with a shared secret)
- [x] How the server triggers the door lock — direct call to the lock controller inside the Flask process (`backend/lock.py`)
- [x] Final handling of late payments — saved as `paid_late`, door stays locked; the owner chooses *refund* or *gave drinks* (unlocks once)
- [x] Back-office login — accounts created on the Pi with `python -m backend create-admin <name>`; the back-office can also unlock the door manually
