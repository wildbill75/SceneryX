import os

# Tests never talk to real online services (leaderboard, crash e-mails): see privacy_consent.py
os.environ.setdefault("SCENERYX_OFFLINE", "1")
