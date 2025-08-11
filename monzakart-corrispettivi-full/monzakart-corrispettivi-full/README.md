# MonzaKart Corrispettivi (FULL)

App Flask per registrare corrispettivi con:
- login/ruoli (dipendente, socio, admin)
- inserimento corrispettivi
- export Excel e stampa PDF
- statistiche settimanali/mensili
- invio report via email ai soli soci (manuale e schedulato)

## Deploy su Render (rapido)

1. Crea repo GitHub `monzakart-corrispettivi` e carica questi file.
2. Su Render: New > Web Service > Connect repo.
   - Build: `pip install -r requirements.txt`
   - Start: `gunicorn -w 2 -k gthread -t 120 -b 0.0.0.0:$PORT app:app`
3. Environment:
   - SECRET_KEY (Generate)
   - DATABASE_URL (Render PostgreSQL - Internal URL)
   - MAIL_USERNAME = monzakart.srl@gmail.com
   - MAIL_PASSWORD = (Password App Gmail)
   - MAIL_FROM = monzakart.srl@gmail.com
   - TZ = Europe/Rome
   - BASE_URL = URL del servizio Render
   - REPORT_SCHEDULE_CRON = 0 8 * * *

## Utenti seed

- roberto@monzakart.it — socio — ChangeMe!
- bianchigabriele4@gmail.com — dipendente — ChangeMe!
- mihailstati0899@gmail.com — dipendente — ChangeMe!
- admin@monzakart.it — admin — Admin123!

Cambia le password dopo il primo login (/utenti).

## Sviluppo locale

```
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
flask --app app.py run --debug
```