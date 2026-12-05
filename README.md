<div align="center">

# 🖨️ PrintPilot AI

### An AI operations agent for printing & stationery businesses

**Take the order → check real records → quote → hold for owner approval → track to delivery.**

![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)
![SQLite](https://img.shields.io/badge/Database-SQLite-003B57?logo=sqlite&logoColor=white)
![Telegram](https://img.shields.io/badge/Channel-Telegram-26A5E4?logo=telegram&logoColor=white)
![WhatsApp](https://img.shields.io/badge/Channel-WhatsApp-25D366?logo=whatsapp&logoColor=white)
![Sheets](https://img.shields.io/badge/Sync-Google%20Sheets-34A853?logo=googlesheets&logoColor=white)
![Tests](https://img.shields.io/badge/Tests-pytest-0A9EDC?logo=pytest&logoColor=white)
![Languages](https://img.shields.io/badge/Voice-English%20%7C%20తెలుగు%20%7C%20हिन्दी-orange)

</div>

---

## 📖 Table of Contents

1. [What is PrintPilot AI?](#-what-is-printpilot-ai)
2. [Big Picture](#-big-picture)
3. [Key Features](#-key-features)
4. [Order Lifecycle](#-order-lifecycle)
5. [How an Order Flows (Sequence)](#-how-an-order-flows-sequence)
6. [Quick Start](#-quick-start)
7. [Guided Demo Walkthrough](#-guided-demo-walkthrough)
8. [Customer Ordering & Delivery](#-customer-ordering--delivery)
9. [Owner Automations](#-owner-automations)
10. [Voice & Language Pipeline](#-voice--language-pipeline)
11. [Integrations & Setup](#-integrations--setup)
12. [Project Structure](#-project-structure)
13. [Going to Production](#-going-to-production)
14. [Testing](#-testing)

---

## 🎯 What is PrintPilot AI?

PrintPilot AI is a **local owner workspace** for a printing and stationery business. It accepts orders from three places, validates them against **actual records and configured rates**, and **holds every issued order for owner confirmation**. Nothing is committed without a human saying yes.

| Principle | What it means |
|---|---|
| 🧾 **Records first** | The agent checks real data (customers, stock, rates), not guesses. |
| 🙋 **Owner in control** | Every order waits for **Approve & issue**. Customers can't set prices, discounts or advances. |
| 🗄️ **SQLite owns the data** | One local source of truth. Google Sheets is an *optional* synchronized register. |
| 🔌 **Works offline** | Order desk, pricing, PDFs, artwork and production run offline after install. |
| 🔍 **Transparent** | The **Agent Activity** panel shows exactly which Python tools ran. |

---

## 🗺️ Big Picture

```mermaid
flowchart LR
    subgraph IN["📥 Order Channels"]
        A1["🖥️ Owner Order Desk"]
        A2["🌐 Customer Portal"]
        A3["💬 Telegram Bot"]
    end

    subgraph CORE["🧠 PrintPilot AI Core"]
        B1["Intake & Parser<br/>English / Telugu / Hindi"]
        B2["Agent Tools<br/>Python tool calls"]
        B3["Pricing Engine<br/>INR rate tiers"]
        B4["Stock & Material<br/>Allocation"]
        B5["Artwork &<br/>Approvals"]
    end

    DB[("🗄️ SQLite<br/>source of truth")]
    OWN{{"👤 Owner<br/>Confirmation"}}

    subgraph OUT["📤 Outputs"]
        C1["📄 Quotation / Order PDFs"]
        C2["📲 Telegram updates"]
        C3["💚 WhatsApp PDF"]
        C4["✉️ Email (SMTP / Outlook)"]
        C5["📊 Google Sheets"]
    end

    A1 --> B1
    A2 --> B1
    A3 --> B1
    B1 --> B2
    B2 <--> DB
    B2 --> B3
    B2 --> B4
    B2 --> B5
    B3 --> OWN
    B4 --> OWN
    B5 --> OWN
    OWN -->|Approve & issue| DB
    DB --> C1
    DB --> C2
    DB --> C3
    DB --> C4
    DB --> C5
```

---

## ✨ Key Features

| | Feature | Details |
|---|---|---|
| 🗣️ | **Natural-language ordering** | Type or record a request. Handles English, Telugu and Hindi, plus mixed phrasing. |
| 🔁 | **Repeat orders** | *"Repeat my last order"*, or `గత ఆర్డర్, పరిమాణం: 180, రేపటికి`. Dates resolve in **IST**. |
| 💰 | **Instant quotations** | Rate tiers in **INR**, downloadable as PDF. |
| 🎨 | **Artwork & approvals** | Upload, preview, request approval, record customer approval, with versions retained. |
| 🏭 | **Production control** | Release is **blocked** on missing artwork or stock shortage. |
| 📦 | **Material allocation** | Reserves stock on approval, tracks waste, and builds a purchase list. |
| 💳 | **Payments** | Record, acknowledge (PDF) and reverse payments. |
| 🔔 | **Automations** | Daily owner briefing and artwork-approval reminders. |
| 📲 | **Multi-channel updates** | Telegram, WhatsApp PDF, email, Google Sheets. |
| 🧪 | **Tested** | Pytest suite using temporary databases and provider test doubles. |

---

## 🔄 Order Lifecycle

```mermaid
stateDiagram-v2
    [*] --> Draft: Message received<br/>(desk / portal / Telegram)
    Draft --> PendingReview: Specs extracted<br/>quotation generated
    PendingReview --> Issued: 👤 Owner clicks<br/>Approve and issue
    PendingReview --> Draft: Owner edits
    Issued --> InProduction: Artwork approved<br/>stock available
    InProduction --> Ready: Actual usage<br/>and waste recorded
    Ready --> Delivered: Mark delivered<br/>(IST timestamp)
    Issued --> Cancelled
    InProduction --> Cancelled: Release unused material
    Delivered --> [*]
    Cancelled --> [*]
```

> 🔒 **Production gate:** an order cannot be released to production while artwork is missing/unapproved or material is short.

```mermaid
flowchart TD
    S["Release to Production?"] --> Q1{"Artwork<br/>approved?"}
    Q1 -- No --> X1["⛔ Blocked: awaiting artwork"]
    Q1 -- Yes --> Q2{"Material<br/>available?"}
    Q2 -- No --> X2["⛔ Blocked: stock shortage<br/>→ shown on purchase list"]
    Q2 -- Yes --> OK["✅ Production released"]
```

---

## 🧭 How an Order Flows (Sequence)

```mermaid
sequenceDiagram
    autonumber
    actor Cust as 🧑 Customer
    participant P as Portal / Telegram
    participant AI as 🤖 PrintPilot Agent
    participant DB as 🗄️ SQLite
    actor Own as 👤 Owner
    participant N as 📲 Notifications

    Cust->>P: "200 brochures, need by Friday"
    P->>AI: Raw text / voice
    AI->>DB: Look up customer, rates, stock
    DB-->>AI: Real records
    AI-->>P: Extracted specifications
    AI->>Own: Pending request + quotation
    Own->>AI: ✅ Approve & issue
    AI->>DB: Save order PP-YYYY-NNNN, reserve material
    AI->>N: Queue confirmation PDF (durable queue)
    N-->>Cust: WhatsApp / Telegram / Email
    Own->>DB: In Production → Ready → Delivered
    DB-->>Cust: Status updates + PDFs
```

---

## 🚀 Quick Start

**Requirements:** Python **3.11+**. Install **ffmpeg** for voice recording and audio uploads.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
test -f .env || cp .env.example .env
python -m printpilot --port 8173
```

Open **http://127.0.0.1:8173** and sign in with:

| Username | Password |
|---|---|
| `admin` | `admin123` |

> ℹ️ The web command binds to **loopback** and defaults to port `8000` if no port is given. Demo data and uploads live in the git-ignored `data/` directory.

**Start a separate, fresh demo** (stop the current server first):

```bash
DATA_DIR=data/fresh-demo python -m printpilot --port 8173
```

Keep `SEED_DEMO_DATA=false` for an empty catalog.

---

## 🧪 Guided Demo Walkthrough

```mermaid
flowchart LR
    D1["1️⃣ Repeat sample<br/>Maple Grove School<br/>₹1,800 quote"] --> D2["2️⃣ New sample order<br/>Meadow Learning Centre<br/>200 brochures"]
    D2 --> D3["3️⃣ Upload artwork<br/>request and record approval"]
    D3 --> D4["4️⃣ Release production<br/>open job card"]
    D4 --> D5["5️⃣ Blocked job demo<br/>400 brochures<br/>stock + artwork missing"]
    D5 --> D6["6️⃣ Payments<br/>record, acknowledge, reverse"]
    D6 --> D7["7️⃣ Ask the desk<br/>natural-language queries"]
```

<details>
<summary><b>📋 Step-by-step instructions</b></summary>

1. **Repeat order:** *Overview → Order Desk → Repeat sample → Process message.* The agent loads Maple Grove School's answer-booklet order and resolves the new date in IST. Review before/after fields and the **₹1,800** quotation, then download it or confirm the draft.
2. **New order + artwork:** Start a **New draft → Sample order** (200 brochures, Meadow Learning Centre). Under **Artwork & approvals**, upload `sample_artwork/PrintPilot-AI-brochure-sample.png`, mark it *awaiting approval*, then record an example customer approval. Release from **Production** and open the card. Printing from the dialog does not change order state.
3. **Blocked job:** The preloaded **400-brochure** job has a stock shortage and missing artwork, so release stays blocked. Open **Payments** on any eligible order to record a sample payment, download the acknowledgement and reverse the entry.
4. **Ask the desk**, then watch the **Agent Activity** panel show the real tools that ran:
   - `Show orders due in the next 3 days`
   - `Show unpaid balances`
   - `Check production blockers`

> All sample businesses, rates, balances and artwork are fictitious.

</details>

---

## 🛒 Customer Ordering & Delivery

```mermaid
flowchart TD
    O1["👤 Owner: Customers → Customer access<br/>creates one-time code (24 h expiry)"] --> O2["🔑 Share code privately"]
    O2 --> C1["🌐 Customer opens portal<br/>/customer"]
    C1 --> C2["⌨️🎙️ Types or records request"]
    C2 --> C3["Sees extracted specs<br/>can send with unknowns<br/>❌ cannot set price or discount"]
    C3 --> R1["📥 Overview → Pending order requests"]
    R1 --> R2{"Owner reviews<br/>quotation first"}
    R2 -->|Approve & issue| R3["📦 Order issued"]
    R3 --> R4["Orders: In Production → Ready"]
    R4 --> R5["✅ Mark delivered (IST)"]
    R5 --> R6["📱 Track orders in portal<br/>PDFs, status, auto updates"]
```

**Good to know**

- 🔁 The portal **remembers the linked customer**. Try `Repeat my last order`.
- 🔤 Add Telugu or alternate spellings under **Customers → Edit → Name aliases**. Similar spellings are suggested for confirmation.
- 📧 Set the shop's public email under **Settings → Business details**. It appears under *Custom printing* for design notes, special finishes and artwork.
- 🌍 `localhost` links work on the demo machine only. For outside customers, use the **Telegram bot** or host the portal behind **HTTPS**.

---

## ⚙️ Owner Automations

```mermaid
flowchart LR
    subgraph B["☀️ Daily Briefing"]
        B1["Telegram /ownerchat"] --> B2["Settings → Automations<br/>chat ID + time (IST)"]
        B2 --> B3["One message per IST date<br/>due jobs · artwork · stock<br/>failed notifications · overdue balances"]
    end

    subgraph A["🎨 Artwork Reminders"]
        A1["Upload artwork"] --> A2["Request approval<br/>⏱ countdown starts"]
        A2 --> A3{"Customer responded?"}
        A3 -- No --> A4["One reminder<br/>Telegram, else email"]
        A3 -- "Yes / cancelled / replaced" --> A5["🛑 Reminders stop"]
    end

    subgraph M["📦 Material Allocation"]
        M1["Product → material + rate"] --> M2["Approve order<br/>→ reserve stock"]
        M2 --> M3["Shortage stays visible<br/>filled in order of issuance"]
        M3 --> M4["Mark Ready → enter real usage + waste"]
        M4 --> M5["🛒 Purchase list<br/>covers open demand + reorder level"]
    end
```

| Automation | Where to enable | Notes |
|---|---|---|
| ☀️ **Daily briefing** | *Settings → Automations* | Start the Telegram worker, send `/ownerchat`, keep the web app running. Sent at or after your configured time, even if the app starts later that day. |
| 🎨 **Artwork reminders** | *Settings → Automations* | Set wait hours and deadline risk window. At-risk deadlines show in **Overview** and the briefing. |
| 📦 **Material allocation** | *Settings → Material stock* | Shows on-hand, reserved and available quantities. Purchases are for owner review. |

---

## 🎙️ Voice & Language Pipeline

Speech attempts providers in this order, falling through when one is disabled or fails:

```mermaid
flowchart LR
    V["🎤 Voice input<br/>≤ 60 s · ≤ 8 MB"] --> G1["1️⃣ Groq<br/>whisper-large-v3-turbo"]
    G1 -. unavailable .-> G2["2️⃣ Google Cloud STT<br/>te-IN · billing required"]
    G2 -. unavailable .-> G3["3️⃣ Local Whisper<br/>offline · free"]
    G3 -. unavailable .-> G4["4️⃣ Google web recognition<br/>best-effort · opt-in"]
    G1 --> T["📝 Editable transcript"]
    G2 --> T
    G3 --> T
    G4 --> T
    T --> P["🧠 Order parser<br/>local EN/TE terms, or Groq LLM<br/>for free-form and mixed language"]
```

| Provider | Cost | Setup |
|---|---|---|
| **Local Whisper** | Free, runs on your computer | Download the [multilingual Whisper Turbo model](https://huggingface.co/ggerganov/whisper.cpp/blob/main/ggml-large-v3-turbo-q5_0.bin) to `data/models/ggml-large-v3-turbo-q5_0.bin`. Auto-discovered. |
| **Groq** | Rate-limited Free tier | `GROQ_API_KEY` and `GROQ_MODEL=openai/gpt-oss-20b`. Stay on Free to avoid Developer-tier charges. |
| **Google Cloud STT** | Billing required | Keep `GOOGLE_CLOUD_STT=false` for no-billing setups. |
| **Google web recognition** | No configured billing | Set `GOOGLE_WEB_STT=true` only if you accept sending audio to that service. |

Choose **English, Telugu or Hindi** before recording, then edit the transcript if needed. One adapter serves the owner desk, customer portal and Telegram.

---

## 🔌 Integrations & Setup

> Put secrets in the git-ignored `.env`, then restart the relevant process. Keep `.env.example` free of secrets. **Settings → Integrations** shows which providers are configured, and **Delivery History** shows whether a provider actually accepted a message.

```mermaid
flowchart TB
    APP["🖨️ PrintPilot AI"]
    APP --> TG["💬 Telegram<br/>free within limits"]
    APP --> WA["💚 WhatsApp Cloud API<br/>confirmation PDF"]
    APP --> SM["✉️ SMTP email<br/>app password"]
    APP --> OL["📨 Outlook via Power Automate<br/>OneDrive folder bridge"]
    APP --> GS["📊 Google Sheets<br/>register + dashboard"]
```

<details>
<summary><b>💬 Telegram</b></summary>

1. Create a bot with `@BotFather` → `/newbot` and set `TELEGRAM_BOT_TOKEN`.
2. Keep the web process running, and in another terminal run:
   ```bash
   python -m printpilot telegram
   ```
3. In **Customers**, choose **Telegram code**. The customer sends `/link CODE`, then `/neworder`.

| Command | Purpose |
|---|---|
| `/link CODE` | Link a customer's Telegram account |
| `/neworder` | Start a new order |
| `/myorders` | List my orders |
| `/status PP-YYYY-NNNN` | Check one order |
| `/language en\|te\|hi` | Choose voice language |
| `/ownerchat` | Owner: register chat for the daily briefing |

</details>

<details>
<summary><b>💚 WhatsApp confirmation PDF</b></summary>

**Approve & issue** saves the reviewed order and queues **one** WhatsApp confirmation PDF. If the customer has an open reply window it sends automatically; otherwise it waits for them to message your business number.

```mermaid
flowchart LR
    A["Approve & issue"] --> B{"Customer linked and<br/>24 h window open?"}
    B -- Yes --> C["📤 PDF sent"]
    B -- No --> D["⏳ Waiting for WhatsApp"]
    D -->|Customer messages business number| C
```

Add to `.env`:

```env
WHATSAPP_BUSINESS_PHONE=
WHATSAPP_PHONE_NUMBER_ID=
WHATSAPP_ACCESS_TOKEN=
WHATSAPP_APP_SECRET=
WHATSAPP_VERIFY_TOKEN=
```

1. In the **Meta App Dashboard**, create an app with the *Connect with customers through WhatsApp* use case. Start with Meta's test number.
2. Generate a verify token: `openssl rand -hex 32`.
3. Expose **only** `/webhooks/whatsapp` over HTTPS (reverse proxy or managed tunnel). Keep the owner workspace on localhost. The app verifies Meta's signature before handling messages.
4. Enable **Settings → Integrations → WhatsApp confirmation PDF**, then use **Customers → WhatsApp link** to link a test customer (they send the prefilled message within 15 minutes). `STOP` disconnects.

History shows **Waiting for WhatsApp** (customer must link/message) or **Sent** (Meta accepted the PDF).

💡 For a no-cost setup, use a dedicated sender with no payment method. PrintPilot sends only document replies inside the 24-hour service window, with no billable templates.

</details>

<details>
<summary><b>✉️ SMTP email</b></summary>

```env
SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_STARTTLS=true
SMTP_FROM=you@example.com
SMTP_USERNAME=you@example.com
SMTP_PASSWORD=<app password>
```

Enable **Email order PDFs and updates** in **Settings → Integrations**. Confirmation, production, ready, delivery and cancellation updates each include a customer PDF with status and order revision.

> Personal Outlook.com SMTP requires OAuth2, which this adapter doesn't use (username + app password only). Use the Power Automate route below.

</details>

<details>
<summary><b>📨 Outlook through Power Automate (work/school account)</b></summary>

```mermaid
flowchart LR
    APP["PrintPilot AI"] -->|writes JSON| OB["📁 OneDrive<br/>PrintPilot AI/Outbox"]
    OB --> PA["⚡ Power Automate<br/>every 5 min, sequential"]
    PA --> CHK{"Receipt exists?"}
    CHK -- "404 no" --> RES["Reserve receipt<br/>status: processing"]
    RES --> SEND["📧 Office 365 Outlook<br/>Send email V2 + PDF"]
    SEND --> UPD["Update receipt<br/>sent or failed"]
    UPD --> RC["📁 Receipts"]
    RC -->|syncs back| APP
    CHK -- "exists" --> SKIP["Skip, no duplicate"]
```

Set the synced folder path in `.env`:

```env
OUTLOOK_FLOW_DIRECTORY="/your/synced/OneDrive/PrintPilot AI"
```

Writing the receipt **before** sending prevents duplicate emails if the flow stops mid-run. Delivery history shows **Awaiting Outlook** until the receipt syncs back, then **Sent** or **Failed**. If a receipt stays at `processing`, check the flow run and Outlook Sent Items, then update it to `sent` or `failed`.

</details>

<details>
<summary><b>📊 Google Sheets register & dashboard</b></summary>

1. Create a dedicated spreadsheet and copy its ID (the part after `/spreadsheets/d/`). Set the workbook time zone to **Kolkata**.
2. Enable the **Google Sheets API**, create a **service account**, download its JSON key into the git-ignored `data/` directory, and share the sheet with the service-account email as **Editor**.
3. Set `GOOGLE_SHEETS_ID` and `GOOGLE_APPLICATION_CREDENTIALS` in `.env`, restart, enable Sheets in **Settings → Integrations**, then click **Sync existing orders**.

PrintPilot creates **PrintPilot AI Orders** (register, updated by order number) and **PrintPilot AI Dashboard** (cards, charts and filters by status, delivery window and customer).

</details>

> 🛡️ **Reliability:** confirmed orders store outgoing deliveries in a **durable queue**. Before manually retrying an interrupted email or Telegram send, check the provider for an earlier delivery.

---

## 📁 Project Structure

```text
Pilot-AI-Operations-Workflow-Automation-Agent/
├── printpilot/          # Application package (run with: python -m printpilot)
├── sample_artwork/      # Demo artwork, e.g. PrintPilot-AI-brochure-sample.png
├── tests/               # Pytest suite
├── .env.example         # Config template (keep secrets out)
├── .gitignore           # Ignores .env, data/, keys
├── requirements.txt     # Python dependencies
└── README.md
```

---

## 🏁 Going to Production

```mermaid
flowchart LR
    P1["DEMO_MODE=false"] --> P2["Fresh DATA_DIR"]
    P2 --> P3["ADMIN_USERNAME +<br/>ADMIN_PASSWORD ≥ 12 chars<br/>before first boot"]
    P3 --> P4["HTTPS reverse proxy<br/>COOKIE_SECURE=true"]
    P4 --> P5["Configure products, units,<br/>material usage, rate tiers"]
    P5 --> P6["💾 Back up SQLite<br/>+ artwork directory"]
```

- 🗃️ SQLite **migrations run at startup**. Use SQLite's backup method and keep the matching artwork directory.
- 💱 Rates and currency calculations use **INR**.
- 📄 PDFs are business documents. Artwork previews and inferred raster DPI are **basic checks**. Original files are retained across versions and production release.
- 👥 Existing secure admins can be managed from **Settings**.

---

## ✅ Testing

```bash
python -m pytest -q
```

Tests use **temporary databases** and cover:

| Area | Coverage |
|---|---|
| 🔐 Security | Authentication, identity isolation |
| 🗣️ Intake | Telugu intake, voice (compressed-audio test runs when ffmpeg is installed) |
| 📋 Orders | Owner approval, draft versions, quotations, PDFs, workflow |
| 🎨 Production | Artwork, payments, delivery status and retries |
| 📊 Reporting | Sheets dashboard requests |

Provider tests use test doubles, so no real accounts are needed.

---

<div align="center">

**Built for the owner. Verified against real records. Approved by a human.**

</div>
