# PrintPilot AI

PrintPilot AI is a local owner workspace for a printing and stationery business. It takes orders from the owner Order Desk, customer portal, or Telegram, checks actual records and configured rates, and holds each issued order for owner confirmation. SQLite owns the data. Google Sheets is an optional synchronized register.

## Run the demonstration

Use Python 3.11 or newer. Install ffmpeg for voice recording and audio uploads. The order desk, pricing, PDFs, artwork and production can run offline after dependency installation.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
test -f .env || cp .env.example .env
python -m printpilot --port 8173
```

Open [http://127.0.0.1:8173](http://127.0.0.1:8173) and sign in with **admin / admin123**. The web command binds to loopback and defaults to port 8000 when no port is provided. The demo database and uploads live in the ignored `data/` directory.

### Try the owner workflow

1. From **Overview**, open **Order Desk**. Choose **Repeat sample**, then **Process message**. The agent loads Maple Grove School's sample answer booklet order and resolves the new date in IST. Review the before-and-after fields and the ₹1,800 quotation. Download the quotation or confirm the draft to issue an order.
2. Start a **New draft** and choose **Sample order**. Confirm the 200-brochure order for Meadow Learning Centre. Under **Artwork & approvals**, upload `sample_artwork/PrintPilot-AI-brochure-sample.png`, mark it awaiting approval, then record an example customer approval. Release production from **Production** and open the card. The print dialog leaves order state unchanged.
3. The preloaded 400-brochure job in **Overview** has a stock shortage and missing artwork. Its production release stays blocked. Open **Payments** on any eligible order to record a sample payment, download the acknowledgement and reverse the entry.
4. Ask the desk **“Show orders due in the next 3 days”**, **“Show unpaid balances”**, or **“Check production blockers”**. The Agent Activity panel displays the Python tools that actually ran.

Sample businesses, rates, balances and artwork are fictitious. To start a separate fresh demo, run `DATA_DIR=data/fresh-demo python -m printpilot --port 8173` with the current server stopped. Keep `SEED_DEMO_DATA=false` for an empty catalog.

## Customer ordering and delivery

1. In the owner workspace, open **Customers** and choose **Customer access** beside the relevant customer. Create a one-time code and share it privately. It expires after 24 hours.
2. Open [the customer portal](http://127.0.0.1:8173/customer), enter the code, and type or record a request. The customer sees the extracted specifications and can send a request with unknown technical details. They cannot set prices, discounts, or advances.
3. Open the request from **Overview → Pending order requests** as the owner. A complete request puts the quotation first and keeps optional edits collapsed. Choose **Approve & issue** to approve the order. Payment entry and production changes are separate operational actions.
4. In **Orders**, move the job through **In Production → Ready**. Choose **Mark delivered** to record the delivery in IST. **Track orders** in the customer portal shows requests, issued orders, PDFs, and delivery status. Configured email and Telegram connections send status updates automatically.
5. Under **Settings → Business details**, set the shop's public business email. It appears under **Custom printing** in the customer portal for design notes, special finishes, and artwork. An Outlook address works here even when delivery email uses another provider.

The customer portal remembers the linked customer across requests. Try `Repeat my last order` or `గత ఆర్డర్, పరిమాణం: 180, రేపటికి`. In the owner desk, identify the customer once in a draft, then ask to repeat an order. Add Telugu or alternate spellings under **Customers → Edit → Name aliases**. Similar spellings are suggested for confirmation. The localhost link is for the demo machine. For outside customers, use the linked Telegram bot or host the portal behind HTTPS at an address they can reach.

## Owner automations

- **Daily briefing.** Start the Telegram worker and send `/ownerchat` in a private chat with your PrintPilot bot. In **Settings → Automations**, paste your chat ID, choose the **Briefing time (IST)**, enable the briefing, and save. Keep the web app running. The job attempts one message per IST date at or after the configured time, including when the app starts later that day. It includes due jobs, artwork, stock, failed notifications, and balances past the order’s scheduled delivery date. Recent briefing outcomes are visible in the same settings tab.
- **Artwork reminders.** In **Settings → Automations**, enable reminders and set the wait in hours and the deadline risk window. In an order, upload artwork and choose **Request approval** to start the countdown. PrintPilot queues one reminder per artwork approval request via the linked Telegram chat or, if unavailable, configured email. A response awaiting owner review, approval, cancellation, or replacement artwork stops queued reminders before they reach the provider. At-risk deadlines are shown in **Overview** and the owner briefing.
- **Material allocation.** Set each product’s material and consumption rate. When you approve the order, PrintPilot reserves available quantities and keeps any shortage visible. New stock and cancellations fill remaining demand in order of issuance, with existing allocations kept in place. When marking a job **Ready**, enter actual usage, including waste. A cancellation during production lets you record any material already used and release the balance. **Settings → Material stock** shows on-hand, reserved, and available quantities plus a purchase list sized to cover open demand and restore the reorder level. Purchases are for owner review.

## Provider setup and costs

Enter secrets in the ignored `.env` file and restart the relevant process. Keep `.env.example` blank for secrets. The status in **Settings → Integrations** shows configured providers. Delivery History shows whether the provider accepted an actual message.

### Voice and language

- **Local Whisper** runs on your computer with no account or usage fees. With ffmpeg and the project requirements installed, download the [multilingual Whisper Turbo model](https://huggingface.co/ggerganov/whisper.cpp/blob/main/ggml-large-v3-turbo-q5_0.bin) into `data/models/ggml-large-v3-turbo-q5_0.bin`. The app discovers it automatically. The quantized small model is a lighter alternative. Choose English, Telugu, or Hindi before you record, then edit the transcript if needed. The local text parser handles common English and Telugu order terms and numbers. Groq handles a broader range of free-form and mixed-language requests.
- **Groq** offers a rate-limited Free tier. Create a key on the Free tier and set `GROQ_API_KEY` with `GROQ_MODEL=openai/gpt-oss-20b`. The same key enables `whisper-large-v3-turbo` as the first speech provider. Stay on Free to avoid Developer-tier charges. [Create a Groq key](https://console.groq.com/docs/quickstart) · [Free-tier limits](https://console.groq.com/docs/rate-limits) · [Billing](https://console.groq.com/docs/billing-faqs)
- **Google Cloud Speech-to-Text** supports `te-IN` and requires billing to be enabled, with usage charges beyond the applicable allowance. Keep `GOOGLE_CLOUD_STT=false` for a no-billing setup. If you later choose to enable it, set up the API and Application Default Credentials or `GOOGLE_APPLICATION_CREDENTIALS`. [Google setup](https://docs.cloud.google.com/speech-to-text/docs/setup) · [Pricing](https://cloud.google.com/speech-to-text/pricing)
- **Google speech recognition** is the optional best-effort SpeechRecognition fallback. Set `GOOGLE_WEB_STT=true` if you accept sending audio to that service. It has no configured cloud billing account in this app and its shared web endpoint may be unavailable. Local Whisper is the default credential-free route.

Speech attempts enabled providers in this order: Groq, Google Cloud Speech-to-Text, local Whisper, then Google web recognition. Each recording is limited to 60 seconds and 8 MB. The same adapter serves the owner desk, customer portal, and Telegram.

### Telegram

Normal bot use is free within Telegram's limits. Create a bot with `@BotFather` using `/newbot` and set `TELEGRAM_BOT_TOKEN`. Keep the web process running and start `python -m printpilot telegram` in one other terminal on macOS or Linux. Under **Customers**, select **Telegram code**. The customer sends `/link CODE` and then `/neworder` in a private chat. They can track orders with `/myorders` or `/status PP-YYYY-NNNN`, and choose voice language with `/language en|te|hi`. [Telegram bot setup and limits](https://core.telegram.org/bots/faq)

### WhatsApp confirmation PDF

**Approve & issue** saves the reviewed order and queues one WhatsApp confirmation PDF. A linked customer with an open WhatsApp reply window gets the PDF automatically. Otherwise the queue waits for the customer to message your business number, then the web process sends it. Later production stages do not create WhatsApp messages. Telegram, email, and Sheets continue to follow their own preferences.

1. In the [Meta App Dashboard](https://developers.facebook.com/apps/), create an app with the **Connect with customers through WhatsApp** use case. In **WhatsApp → API Setup**, start with Meta's test number and add your own WhatsApp number as a test recipient. To go live, register your business sender number and use a system-user access token with the `whatsapp_business_messaging` permission. [Cloud API setup](https://developers.facebook.com/documentation/business-messaging/whatsapp/get-started/) · [Access tokens](https://developers.facebook.com/documentation/business-messaging/whatsapp/access-tokens)
2. Set these values in the ignored `.env` and restart PrintPilot AI. Find the phone number ID and access token in the WhatsApp API setup, and the app secret under the Meta app's **Settings → Basic**. Generate your own verification token with `openssl rand -hex 32` and use the same value in Meta's webhook configuration.

   ```dotenv
   WHATSAPP_BUSINESS_PHONE=
   WHATSAPP_PHONE_NUMBER_ID=
   WHATSAPP_ACCESS_TOKEN=
   WHATSAPP_APP_SECRET=
   WHATSAPP_VERIFY_TOKEN=
   ```

   `WHATSAPP_BUSINESS_PHONE` is the sender's international phone number as digits only, including country code. The phone number ID is a separate identifier from Meta.

3. Publish **only** `/webhooks/whatsapp` through an HTTPS reverse proxy or managed tunnel to the running local app. Keep the demo owner workspace on localhost. Configure the HTTPS callback URL and your verify token in **WhatsApp → Configuration** or **Use cases → Customize → Configuration**, then subscribe to `messages` for the business account. Ensure proxy logs omit webhook query strings. The app verifies Meta's signature before handling incoming messages. [Webhook setup](https://developers.facebook.com/documentation/business-messaging/whatsapp/webhooks/create-webhook-endpoint)
4. Enable **Settings → Integrations → WhatsApp confirmation PDF**. In **Customers**, choose **WhatsApp link** for a test customer and privately share the link. Ask them to open it and send its prefilled message within 15 minutes. That one-time message links their WhatsApp account and opens the reply window. The customer can send `STOP` to disconnect.
5. Review the quotation and click **Approve & issue** once. In the order's **History**, **Waiting for WhatsApp** means the customer still needs to link or send a fresh message. **Sent** means Meta accepted the PDF. If a send was interrupted after submission, check the chat before sending the PDF again.

For a no-cost setup, use a dedicated sender and leave its Meta payment method unset. Meta currently includes 1,000 service messages per sender number per month and blocks over-quota service messages without a payment method. PrintPilot sends only document replies within the 24-hour customer service window and does not use billable templates. [Meta pricing and free tier](https://developers.facebook.com/documentation/business-messaging/whatsapp/pricing#free-tier-of-monthly-service-messages)

### SMTP email and Outlook

1. Use an SMTP mailbox you already have that supports username plus an application password. For an eligible Gmail account, enable 2-Step Verification and create an app password. Set `SMTP_HOST=smtp.gmail.com`, `SMTP_PORT=587`, `SMTP_STARTTLS=true`, `SMTP_FROM` and `SMTP_USERNAME` to the mailbox address, and `SMTP_PASSWORD` to the app password. [Google app passwords](https://support.google.com/accounts/answer/185833)
2. Add a recipient email under **Customers**. In **Settings → Integrations**, enable **Email order PDFs and updates**. Issue a test order to an inbox you control and check **Delivery history**. Confirmations, production, ready, delivery and cancellation updates include a customer PDF with the status and order revision.
3. Personal Outlook.com SMTP requires OAuth2. The current SMTP adapter uses username and application password authentication. For Power Automate, Microsoft requires a work or school sign-in. An eligible free tenant can use standard connectors to build an owner digest with **Recurrence → Google Sheets Get rows → Office 365 Outlook Send an email (V2)**. Check the tenant's license and connector policies before building a direct app-triggered flow. The application sends its own authenticated customer messages and keeps owner approval in the workspace. [Outlook SMTP](https://support.microsoft.com/en-gb/outlook/pop-imap-and-smtp-settings-for-outlook-com) · [Power Automate sign-in](https://learn.microsoft.com/en-us/power-automate/frequently-asked-questions) · [Free-license capabilities](https://learn.microsoft.com/en-us/power-platform/admin/power-automate-licensing/types) · [Standard Sheets connector](https://learn.microsoft.com/en-us/connectors/googlesheet/)

### Outlook through Power Automate

Use your Microsoft 365 work mailbox and a private **OneDrive for Business** folder synced to this computer. This setup uses standard connectors and the mailbox's existing license. In Power Automate, check that your tenant allows **OneDrive for Business** and **Office 365 Outlook** before proceeding. [OneDrive connector](https://learn.microsoft.com/en-us/connectors/onedriveforbusiness/) · [Office 365 Outlook connector](https://learn.microsoft.com/en-us/connectors/office365/)

1. Sign in to OneDrive on this computer using the same work account. On the OneDrive website, create a private folder called **PrintPilot AI** with two subfolders called **Outbox** and **Receipts**. Wait until both appear in Finder. Select the **PrintPilot AI** folder in Finder and press **Option–Command–C** to copy its path for `.env`.
2. In Power Automate, create a **Scheduled cloud flow** using your work account. Set **Recurrence** to every five minutes. Use one concurrent run and keep **Apply to each** sequential so a second run cannot send the same notification while the first is still processing.
3. Add **OneDrive for Business → List files in folder** and choose **PrintPilot AI/Outbox**. Use its `value` output as **From** in **Filter array**. Paste this in **Edit in advanced mode**. Then use **Body** from **Filter array** for **Apply to each**.

   ```text
   @and(equals(item()?['IsFolder'], false), endsWith(toLower(item()?['Name']), '.json'))
   ```

4. Inside the loop, add **OneDrive for Business → Get file content**, name it `Read_file`, and select the current file's **Id**. Set **Infer Content Type** to **No** where offered. Add a **Compose** action named `Read_notification` with this expression.

   ```text
   json(base64ToString(body('Read_file')?['$content']))
   ```

5. Add **OneDrive for Business → Get file metadata using path**, named `Check_receipt`. In **File Path**, use this expression. Configure the next **Condition** to run after `Check_receipt` succeeds or fails. Send only when its HTTP status equals **404**, which means this notification has no existing receipt. For any other status, leave the branch empty. Use a test run to confirm a missing file produces 404 in your connector.

   ```text
   concat('/PrintPilot AI/Receipts/', outputs('Read_notification')?['notification_id'], '.json')
   ```

   ```text
   equals(outputs('Check_receipt')?['statusCode'], 404)
   ```

6. In the **Yes** branch, add **OneDrive for Business → Create file**. Name it `Reserve_receipt`, choose **PrintPilot AI/Receipts**, and enter these two expressions using **fx**. Writing this file before sending prevents a later run from sending the same email if the flow stops after Outlook accepts it.

   ```text
   concat(outputs('Read_notification')?['notification_id'], '.json')
   ```

   ```text
   concat('{"notification_id":"', outputs('Read_notification')?['notification_id'], '","status":"processing"}')
   ```

7. After `Reserve_receipt`, add **Office 365 Outlook → Send an email (V2)**, name it `Send_PDF`, and sign in as your work mailbox. Map **To**, **Subject**, **Body**, and **Attachments** as shown below. In **Attachments**, use the option to enter the entire array. Set the email action's retry policy to **None** so you can review ambiguous failures before attempting another send.

   ```text
   To           outputs('Read_notification')?['to']
   Subject      outputs('Read_notification')?['subject']
   Body         outputs('Read_notification')?['body_html']
   Attachments  outputs('Read_notification')?['attachments']
   ```

8. Add **OneDrive for Business → Update file** after `Send_PDF`. Select **Id** from `Reserve_receipt` for the **File** field. In **Run after**, select **Is successful**, **Has failed**, and **Has timed out**. Use this expression for **File Content**.

   ```text
   concat('{"notification_id":"', outputs('Read_notification')?['notification_id'], '","status":"', if(equals(actions('Send_PDF')?['status'], 'Succeeded'), 'sent', 'failed'), '"}')
   ```

9. Save and turn on the flow. Add the absolute path of the synced **PrintPilot AI** folder to `.env`, then restart PrintPilot AI. The Outlook flow uses your Microsoft connection. The app needs only the folder path.

   ```dotenv
   OUTLOOK_FLOW_DIRECTORY="/your/synced/OneDrive/PrintPilot AI"
   ```

10. In **Settings → Integrations**, enable **Email order PDFs and updates**. Set a test customer's email to an inbox you control. Submit and approve a test order. **Delivery history** shows **Awaiting Outlook** until the final receipt syncs back, then **Sent** or **Failed**. Check that the PDF opens and shows the stage. A new PDF goes out when you move the order through **In Production**, **Ready**, and **Delivered**, or cancel it. The same PDF goes to a linked Telegram chat when Telegram updates are enabled.

The flow evaluates the folder on its schedule. If a receipt stays at `processing`, check the flow run and Outlook Sent Items. Once you verify the outcome, update the receipt to `sent` or `failed` so PrintPilot can record it. Move request files with final receipts out of **Outbox** as it grows. Keep the receipts in place.

### Google Sheets register and dashboard

1. Create a dedicated Google spreadsheet. Copy the ID from the part of its address after `/spreadsheets/d/` and before the next slash. Set the workbook time zone to Kolkata for deadline formulas.
2. In a Google Cloud project, enable the **Google Sheets API**. Create a service account, download its JSON key, and place it under the ignored `data/` directory. Share the spreadsheet with that service account's email as **Editor**. The Sheets API has no additional usage cost within its quotas. [Service accounts and sharing](https://developers.google.com/workspace/guides/create-credentials) · [API quotas and cost](https://developers.google.com/workspace/sheets/api/limits)
3. Set `GOOGLE_SHEETS_ID` and `GOOGLE_APPLICATION_CREDENTIALS` in `.env`. Restart, enable Sheets under **Settings → Integrations**, then click **Sync existing orders**.
4. PrintPilot AI creates **PrintPilot AI Orders** and **PrintPilot AI Dashboard**. The register updates by order number after confirmation, payment, status, artwork, and affected stock changes. The dashboard recalculates from that register. Use its status, delivery-window, and customer selectors to filter the cards, charts, and order list. Use **Sync existing orders** once to backfill historical orders.

The confirmation transaction stores configured outgoing deliveries in a durable queue. Before manually retrying an interrupted email or Telegram send, check the provider for an earlier delivery.

## Business setup and data

Set `DEMO_MODE=false`, choose a fresh `DATA_DIR`, and provide `ADMIN_USERNAME` and `ADMIN_PASSWORD` of at least 12 characters before first boot for real business use. Existing secure admins can be managed from **Settings**. Use HTTPS and `COOKIE_SECURE=true` for a secured reverse proxy. SQLite migrations run at startup. Back up the database with SQLite's backup method and retain the matching artwork directory.

Choose required product fields, sale units, material usage and rate tiers under Settings. Rates and currency calculations use INR. Stock checks use the configured material per sale unit or per page. They report availability without reserving or deducting material. PDFs are business documents. Artwork previews and inferred raster DPI are basic checks. Original files are retained across versions and production release.

## Tests

```sh
python -m pytest -q
```

Tests create temporary databases and cover identity isolation, Telugu intake, owner approval, delivery status, Sheets dashboard requests, and the order workflow. They also cover authentication, draft versions, quotations, PDFs, artwork, payments, and delivery retries. The provider tests use test doubles. The compressed-audio test runs ffmpeg when it is installed.
