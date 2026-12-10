"""Konstanten der Integration PlayStation 5."""

from __future__ import annotations

from datetime import timedelta

DOMAIN = "ps5"

CONF_ACCOUNT_ID = "account_id"
CONF_PIN = "pin"
CONF_NPSSO = "npsso"
# Optionaler Cloud-Teil: PSN-Konto und das zuletzt erhaltene Erneuerungs-Token (+ Ablauf als Unix-Zeit)
CONF_PSN_ACCOUNT_ID = "psn_account_id"
CONF_PSN_TOKEN = "psn_refresh_token"
CONF_PSN_EXPIRES = "psn_refresh_expires"
# NPSSO der Cloud: hält ~2 Monate, damit holt die Integration selbst neue Erneuerungs-Tokens (die nur ~10 Tage halten)
CONF_PSN_NPSSO = "psn_npsso"
CONF_DISABLE_CLOUD = "disable_cloud"
# Setup: also use the NPSSO entered for the account ID for the PSN cloud
CONF_PSN_CLOUD = "psn_cloud"
# Additional PSN profiles (#3): config subentries of the console entry, read with the owner's token
SUBENTRY_PROFILE = "profile"
CONF_ONLINE_ID = "online_id"
# Option (#4): a button or script that wakes the console when it is fully off (no answer to the status query)
CONF_WAKE_ENTITY = "wake_entity"
CONF_REGIST_KEY = "regist_key"
CONF_RP_KEY = "rp_key"

# DDP ist eine kleine UDP-Anfrage – alle 5 s reicht, damit Automationen (HDMI-Umschalten) schnell reagieren
UPDATE_INTERVAL = timedelta(seconds=5)
# So lange zeigen wir nach Aufwecken/Ruhemodus den erwarteten Zustand, bis die PS5 ihn meldet
TRANSITION_SECONDS = 45
# Waking through the wake entity (#4) starts a console that is fully off: it takes longer to answer
WAKE_ENTITY_TRANSITION_SECONDS = 120
