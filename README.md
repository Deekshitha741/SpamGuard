# SpamGuard

An automated Gmail spam cleaner. A small pre-trained AI model scans your inbox twice a day on GitHub's servers, moves likely spam into a `spammail` label, and a local dashboard lets you review it and clear it in bulk.

> **Status: work in progress.** This is a personal learning project and I am still building it. I will keep updating the code, this README, the numbers below and the roadmap gradually, so expect things to change. See the [Changelog](#changelog).

## What it does

- Scans **existing** inbox emails (in batches) and **new** ones (every 12 hours).
- Moves spam into a separate label called `spammail` and out of the inbox. Nothing is deleted automatically.
- Marks every scanned email with `checked-mail` so it is never scanned twice (labels are the only "database").
- Review dashboard with search, sender chips, select all (across all pages) and **Move to Trash**.
- A "Not spam" button that restores an email and adds its sender to `allowlist.txt`.
- Never touches starred emails or senders in `allowlist.txt`.

## How it works

```
GitHub Actions (6:00 AM and 6:00 PM IST)
   └─ filter_inbox.py
        Gmail API -> unchecked inbox emails -> AI model -> spam score (0 to 1)
        score >= 0.85 -> label "spammail", leave inbox
        everything scanned -> label "checked-mail"

Your laptop (when you want to review)
   └─ dashboard (FastAPI) -> review "spammail" -> Trash / Not spam
```

## Tech stack

| Part | Tool |
|---|---|
| Language | Python 3.12 |
| Gmail access | Gmail API, `google-api-python-client`, OAuth 2.0 |
| Spam model | [`mrm8488/bert-tiny-finetuned-enron-spam-detection`](https://huggingface.co/mrm8488/bert-tiny-finetuned-enron-spam-detection) (4M parameters, Apache-2.0) via Hugging Face `transformers` + PyTorch (CPU) |
| Automation | GitHub Actions (cron schedule, secrets, model cache) |
| Dashboard | FastAPI, Jinja2, vanilla JavaScript |
| Reminders | Google Calendar events (set manually) |

## Project structure

```
spamguard/
├── .github/workflows/spamguard.yml   # schedule + what GitHub runs
├── auth.py                # run locally once to log in to Gmail
├── gmail_client.py        # Gmail helpers, speed limit, retries
├── model.py               # loads the AI model and scores text
├── filter_inbox.py        # main worker: score, label, move
├── trash_spam.py          # command-line cleanup of the spammail label
├── read_emails.py         # print a few emails (connection test)
├── score_emails.py        # score emails without changing anything
├── test_model.py          # sanity-check the model
├── allowlist.txt          # senders that must never be moved
├── dashboard/             # review dashboard (main.py + templates/index.html)
├── requirements.txt
└── requirements-dashboard.txt
```

## Setup

### 1. Google Cloud (about 10 minutes)
1. Create a project and enable the **Gmail API**.
2. In **Google Auth Platform**: audience **External**, add your Gmail address as a **test user**, add the scope `https://www.googleapis.com/auth/gmail.modify`.
3. Create an OAuth client of type **Desktop app** and download it as `credentials.json` into the project folder.

### 2. Run locally
```bash
python -m venv .venv
.venv\Scripts\activate            # Windows (macOS/Linux: source .venv/bin/activate)
pip install -r requirements.txt
python auth.py personal           # saves token_personal.json
python test_model.py              # check the model works
python filter_inbox.py personal --limit 100          # dry run, changes nothing
python filter_inbox.py personal --limit 100 --apply  # really move spam
```

`personal` is just a nickname for the account. A second account would be `python auth.py work`, which saves `token_work.json`.

### 3. Automate with GitHub Actions
1. Use a **private** repository.
2. Add a repository secret named `GMAIL_TOKEN_PERSONAL` containing the **entire** contents of `token_personal.json`.
3. Open **Actions -> SpamGuard scan -> Run workflow** to test it. After that it runs at 6:00 AM and 6:00 PM India time (00:30 and 12:30 UTC). Each run stops itself after 45 minutes and continues next time.

### 4. Dashboard (on your laptop)
```bash
pip install -r requirements-dashboard.txt
uvicorn dashboard.main:app
```
Open http://127.0.0.1:8000. Run it from the project folder.

## Security notes

- **Never commit `credentials.json` or `token_*.json`.** They are in `.gitignore`. Anyone with the token can read and label your mailbox. Check with `git status` before every first push.
- The app asks only for the `gmail.modify` permission. It can read, label and move mail to Trash, but it **cannot permanently delete**.
- Emails are scored by the model running on the GitHub runner or your laptop. Email text is not sent to any AI API. GitHub logs print counts only, never subjects or content.
- Trash keeps emails for 30 days. Trash still counts toward your Google storage until you empty it.

## Known limitations

- **The login token expires every 7 days** while the Google app is in Testing mode. The scheduled job then fails (GitHub emails a failure notice). Fix: run `python auth.py personal` and paste the new token into the `GMAIL_TOKEN_PERSONAL` secret. I set a weekly calendar reminder for this. Publishing the app to avoid this needs a verified domain, so I skipped it.
- **Gmail API quota.** Reading a full email costs 60 quota units and Google's limit is about 6,000 units per minute per user, so scanning is capped at roughly 80 emails per minute (the code keeps itself under 5,000). The first clean-up of a large inbox takes a while. Google's docs list different numbers on older pages, so check the current quota page.
- **The model is old and tiny.** It was trained on Enron-era corporate email, so modern phishing and promotions can slip through. See the comparison below.
- Emails already marked `checked-mail` are not rescanned, even after changing the threshold. A `--recheck` option is planned.
- The dashboard has only been tested on one personal mailbox.

## How it compares to other spam models

I did not run my own benchmark yet, so the numbers below are **third-party figures** taken from the model card of another project ([Horizon-Labs/phishing-scam-detector-base](https://huggingface.co/Horizon-Labs/phishing-scam-detector-base)), which tested every model the same way. They are self-reported by a competing model's authors, so treat them as a rough guide, not proof. AUC means how well a model ranks spam above normal mail: 1.0 is perfect, 0.5 is a coin flip.

| Model | Size | Licence | English emails (AUC) | English SMS (AUC) | Note |
|---|---|---|---|---|---|
| **bert-tiny-finetuned-enron-spam-detection (used here)** | **4M** | Apache-2.0 | **0.983** | 0.735 | trained on Enron emails |
| bert-tiny-finetuned-sms-spam-detection | 4M | none given | 0.450 | 0.994 | trained on SMS, fails on email |
| cybersectony/phishing-email-detection-distilbert_v2.4.1 | 67M | Apache-2.0 | 0.999 | 0.759 | English emails and URLs |
| ptouch/phishing-distilbert-cyber207 | 67M | none given | 0.991 | 0.892 | English |
| ealvaradob/bert-finetuned-phishing | 110M | Apache-2.0 | 1.000 | 0.999 | English emails, SMS, URLs |
| mshenoda/roberta-spam | 125M | MIT | 0.996 | 0.999 | English spam messages |
| Horizon-Labs/phishing-scam-detector-base | 307M | Apache-2.0 | 0.978 | 0.978 | multilingual |
| Qwen3.8-27B (prompted teacher) | 27B | Apache-2.0 | 0.996 | 0.986 | reference only |

What this tells me honestly:

- **Size is the strength.** At 4M parameters it is roughly 17x smaller than the 67M models, 27x smaller than the 110M one and 77x smaller than the 307M one, which is why it runs on a free GitHub runner with a CPU-only install.
- **Accuracy is decent, not the best.** On English email it scores 0.983, slightly behind larger English models (0.991 to 1.000). The source notes that several English baselines were trained on or near these classic test sets, so their scores are probably inflated.
- **It is narrow.** It is weak on SMS (0.735) and on messages in other languages, where the same table shows it flagging far too many normal messages at the default 0.5 cutoff. This project uses a stricter 0.85 cutoff and reviews everything before deleting.
- I am **not** claiming it beats other spam filters. It is a lightweight, free-to-run option, and swapping the model is a one-line change (`MODEL_NAME` in `model.py`).

### My own results (to be filled in)

| Measurement | Result |
|---|---|
| Real emails wrongly moved to `spammail` (sample of 100) | _not measured yet_ |
| Spam missed in the inbox (sample of 100 from `checked-mail`) | _not measured yet_ |
| Threshold used | 0.85 |
| Scan speed in practice | _not measured yet_ (about 80 emails/min expected from the Gmail quota) |

Plan: review 100 emails from each group by hand, then record precision and recall here and update them whenever I change the model or threshold.

## Roadmap

- [ ] Measure real accuracy on my own mailbox and fill in the table above
- [ ] Dashboard speed-up (batch Gmail lookups, cache, preload next page)
- [ ] `--recheck` option to rescan emails after changing the model or threshold
- [ ] Try a stronger model and compare
- [ ] Support a second Gmail account
- [ ] Create the Google Calendar reminder from the app instead of by hand

## Changelog

- **2026-12**: First version. Gmail login, AI scoring, labelling, GitHub Actions schedule, review dashboard, weekly reminders.

## License

Not chosen yet. Add a `LICENSE` file before sharing or reusing the code.
