# Słowo — Polish Vocabulary Trainer (A1–B2)

A lightweight, mobile-first Polish vocabulary web app built for self-hosting on a **Raspberry Pi** with **Docker** and **SQLite**.

## Features
- **3,312 curated Polish words (A1–B2)** (769 A1, 534 A2, 1,001 B1, 1,008 B2) with English meanings, grammar notes, natural Polish example sentences, and synonyms.
- **Enki-style Spaced Repetition (SRS)**:
  - Words you get right space out over growing intervals (`1d → 3d → 7d → …`).
  - Words you get wrong resurface quickly (`~15 min`), get a retry at the end of the session, and show up in **Needs Attention** for one-tap drilling.
- **5 Quiz Modes** (or automatic **Smart Mix**):
  - Meaning Picker (`PL → EN` and `EN → PL`)
  - Fill in the Blank (contextual Polish sentences)
  - Synonym Picker
  - Type Polish (with on-screen `ą ć ę ł ń ó ś ź ż` diacritic bar & diacritic-aware feedback)
- **Mobile PWA**: Installable to iOS/Android Home Screen, light/dark theme, and built-in Polish audio (`pl-PL` Web Speech API).
- **Custom Words & Backups**: Add new Polish words directly from the Lexicon tab and export your SQLite progress as JSON anytime.

## Deploy on Raspberry Pi (Docker)

1. Copy the `slowo` folder to your Raspberry Pi.
2. Start the container:
   ```bash
   docker compose up -d --build
   ```
3. Open on your phone via your Pi's IP address (or Tailscale IP):
   ```
   http://<raspberry-pi-ip>:8080
   ```
4. **Tip (Mobile App Experience)**: On iOS Safari tap **Share → Add to Home Screen** (or on Android Chrome tap **⋮ → Add to Home screen**) to run Słowo fullscreen like a native app.

### Persistent Data
Your SQLite database is stored in the Docker volume `slowo_data` at `/data/vocab.db`, so container rebuilds or updates preserve all your progress and custom words.

## Local Development
```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/uvicorn backend.main:app --reload --port 8000
```
