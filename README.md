![Hackathon cards ride a conveyor through a filter gate; the good ones fly to a phone](.github/readme-assets/hero.svg)

# Unstop Hackathon Alerts

Reads the hackathon listings on Unstop, keeps the ones worth your weekend, and tells you on Telegram.

- Filter by city, online or offline, prize, fee and keywords.
- Change the filters by messaging the bot.
- Never sends the same event twice.
- An optional Groq model judges the unclear ones.
- GitHub Actions runs it on a schedule.

## Run it

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python get_chat_id.py   # finds your Telegram chat id
python main.py          # one scan
python bot_check.py     # talk to the bot
```

Tests: `python -m unittest discover tests`

## Good to know

- Copy `env/.env.example` and fill in your bot token first.

---

Made by [Yashraj Ghemud](https://github.com/yashraj-ghemud).
