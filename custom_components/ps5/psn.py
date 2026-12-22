"""PSN-Konto-ID einmalig aus einem NPSSO-Token holen (nur bei der Einrichtung, danach läuft alles lokal).

Gleicher Weg wie PSNAWP bzw. die HA-Integration „PlayStation Network“: NPSSO-Cookie → Autorisierungscode →
Zugriffstoken → /v1/devices/accounts/me. Das Token wird nicht gespeichert.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
import re
import time
from typing import Any
from urllib.parse import parse_qs, quote, urlparse
import uuid

import aiohttp

AUTHORIZE_URL = "https://ca.account.sony.com/api/authz/v3/oauth/authorize"
TOKEN_URL = "https://ca.account.sony.com/api/authz/v3/oauth/token"
ACCOUNT_URL = "https://dms.api.playstation.com/api/v1/devices/accounts/me"
CLIENT_ID = "09515159-7237-4370-9b40-3806e67c0891"
# Öffentliche Kennung der PS-App (base64 von client_id:secret), wie in PSNAWP
BASIC_AUTH = "Basic MDk1MTUxNTktNzIzNy00MzcwLTliNDAtMzgwNmU2N2MwODkxOnVjUGprYTV0bnRCMktxc1A="
SCOPE = "psn:mobile.v2.core psn:clientapp"
REDIRECT_URI = "com.scee.psxandroid.scecompcall://redirect"


class PSNError(Exception):
    """Sony nicht erreichbar oder unerwartete Antwort."""


class PSNTokenError(PSNError):
    """NPSSO-Token falsch oder abgelaufen."""


class PSNNotVisibleError(PSNError):
    """Sony refuses to show this user's data (HTTP 403/404): not friends, privacy settings, or no such user."""


def clean_npsso(value: str) -> str:
    """Erlaubt auch das ganze kopierte JSON {"npsso":"…"}."""
    value = value.strip()
    if value.startswith("{") and '"npsso"' in value:
        value = value.split('"npsso"', 1)[1].split('"')[1]
    return value


TOKEN_HEADERS = {
    "Authorization": BASIC_AUTH,
    "Content-Type": "application/x-www-form-urlencoded",
    "User-Agent": "com.sony.snei.np.android.sso.share.oauth.versa.USER_AGENT",
}
API_HEADERS = {"Accept-Language": "de-DE,de;q=0.9", "Country": "DE", "User-Agent": "Mozilla/5.0 (Linux; Android 14)"}
PROFILE_URL = "https://m.np.playstation.com/api/userProfile/v1/internal/users/{account_id}/profiles"
PRESENCE_URL = "https://m.np.playstation.com/api/userProfile/v2/internal/users/{account_id}/basicPresences"
TROPHY_URL = "https://m.np.playstation.com/api/trophy/v1/users/{account_id}/trophySummary"
# Latest trophy (#2): the most recently updated title, the user's trophies in it, and the title's trophy texts
TITLES_URL = "https://m.np.playstation.com/api/trophy/v1/users/{account_id}/trophyTitles"
EARNED_URL = (
    "https://m.np.playstation.com/api/trophy/v1/users/{account_id}/npCommunicationIds/{np_id}/trophyGroups/all/trophies"
)
TITLE_TROPHIES_URL = "https://m.np.playstation.com/api/trophy/v1/npCommunicationIds/{np_id}/trophyGroups/all/trophies"
# Online ID -> account ID for additional profiles (#3), the same legacy endpoint PSNAWP's User.from_online_id uses
LOOKUP_URL = "https://us-prof.np.community.playstation.net/userProfile/v1/users/{online_id}/profile2"
# PSN online IDs: 3 to 16 letters, digits, hyphens and underscores
ONLINE_ID = re.compile(r"^[A-Za-z0-9_-]{3,16}$")


async def async_token_from_npsso(session: aiohttp.ClientSession, npsso: str) -> dict[str, Any]:
    """NPSSO → Token-Antwort (access_token, refresh_token, expires_in, refresh_token_expires_in)."""
    cid = str(uuid.uuid4())
    try:
        async with asyncio.timeout(20):
            resp = await session.get(
                AUTHORIZE_URL,
                # Parameter und Kopfzeilen 1:1 wie PSNAWP 3.0.3 (Authenticator.get_authorization_code)
                params={
                    "access_type": "offline",
                    "cid": cid,
                    "client_id": CLIENT_ID,
                    "device_base_font_size": "10",
                    "device_profile": "mobile",
                    "elements_visibility": "no_aclink",
                    "enable_scheme_error_code": "true",
                    "no_captcha": "true",
                    "PlatformPrivacyWs1": "minimal",
                    "redirect_uri": REDIRECT_URI,
                    "response_type": "code",
                    "scope": SCOPE,
                    "service_entity": "urn:service-entity:psn",
                    "service_logo": "ps",
                    "smcid": "psapp:signin",
                    "support_scheme": "sneiprls",
                    "turnOnTrustedBrowser": "true",
                    "ui": "pr",
                },
                headers={
                    "Cookie": f"npsso={clean_npsso(npsso)}",
                    "Content-Type": "application/x-www-form-urlencoded",
                    "X-Requested-With": "com.scee.psxandroid",
                    "Sec-Fetch-Dest": "document",
                    "Sec-Fetch-Mode": "navigate",
                    "Sec-Fetch-Site": "same-site",
                    "Sec-Fetch-User": "?1",
                },
                allow_redirects=False,
            )
            async with resp:
                location = resp.headers.get("Location", "")
            query = parse_qs(urlparse(location).query)
            if "code" not in query:
                raise PSNTokenError("NPSSO abgelehnt")

            resp = await session.post(
                TOKEN_URL,
                headers=TOKEN_HEADERS | {"X-Psn-Correlation-Id": cid},
                data={
                    "cid": cid,
                    "code": query["code"][0],
                    "grant_type": "authorization_code",
                    "redirect_uri": REDIRECT_URI,
                    "scope": SCOPE,
                    "token_format": "jwt",
                },
            )
            async with resp:
                if resp.status != 200:
                    raise PSNError(f"Token: HTTP {resp.status}")
                token: dict[str, Any] = await resp.json(content_type=None)

    except (TimeoutError, aiohttp.ClientError, KeyError, ValueError) as err:
        raise PSNError(str(err)) from err
    if "access_token" not in token:
        raise PSNError("no token in the answer")
    return token


async def async_account_id_for_token(session: aiohttp.ClientSession, access_token: str) -> str:
    try:
        async with asyncio.timeout(20):
            resp = await session.get(ACCOUNT_URL, headers={"Authorization": f"Bearer {access_token}"})
            async with resp:
                if resp.status != 200:
                    raise PSNError(f"Konto: HTTP {resp.status}")
                account: dict[str, Any] = await resp.json(content_type=None)
    except (TimeoutError, aiohttp.ClientError, ValueError) as err:
        raise PSNError(str(err)) from err
    account_id = str(account.get("accountId", ""))
    if not account_id.isdigit():
        raise PSNError("no account ID in the answer")
    return account_id


class PSNClient:
    """Cloud-Teil nach der Einrichtung: hält das Zugriffstoken frisch und liefert Präsenz, Trophäen, Profil.

    Sony gibt bei jeder Erneuerung ein neues Erneuerungs-Token mit (Ablauf bleibt gleich); `on_new_token` schreibt
    es zurück in den Konfigurationseintrag, damit HA immer das neueste hat. Neue Tokens per NPSSO holt cloud.py.
    """

    def __init__(
        self,
        session: aiohttp.ClientSession,
        account_id: str,
        refresh_token: str,
        on_new_token: Callable[[dict[str, Any]], None],
        language: str = "de",
    ) -> None:
        self._session = session
        # Trophy names and descriptions follow the HA language (Sony falls back to English for unknown ones)
        self._text_language = text_language(language)
        self.account_id = account_id
        self._refresh_token = refresh_token
        self._on_new_token = on_new_token
        self._access_token: str | None = None
        self._access_until = 0.0
        self.refresh_expires_at: float | None = None

    async def _token(self) -> str:
        if self._access_token and time.time() < self._access_until - 60:
            return self._access_token
        try:
            async with asyncio.timeout(20):
                resp = await self._session.post(
                    TOKEN_URL,
                    headers=TOKEN_HEADERS,
                    data={
                        "refresh_token": self._refresh_token,
                        "grant_type": "refresh_token",
                        "scope": SCOPE,
                        "token_format": "jwt",
                    },
                )
                async with resp:
                    if resp.status in (400, 401):
                        raise PSNTokenError("Erneuerungs-Token abgelaufen")
                    if resp.status != 200:
                        raise PSNError(f"Token: HTTP {resp.status}")
                    token: dict[str, Any] = await resp.json(content_type=None)
        except (TimeoutError, aiohttp.ClientError, ValueError) as err:
            raise PSNError(str(err)) from err
        self.store(token)
        return str(token["access_token"])

    def store(self, token: dict[str, Any]) -> None:
        """Neue Token-Antwort übernehmen (auch direkt nach der Einrichtung)."""
        now = time.time()
        self._access_token = str(token["access_token"])
        self._access_until = now + float(token.get("expires_in", 3600))
        if token.get("refresh_token"):
            self._refresh_token = str(token["refresh_token"])
        if token.get("refresh_token_expires_in"):
            self.refresh_expires_at = now + float(token["refresh_token_expires_in"])
        self._on_new_token({"refresh_token": self._refresh_token, "refresh_expires_at": self.refresh_expires_at})

    async def _get(
        self, url: str, params: dict[str, str] | None = None, *, language: str | None = None
    ) -> dict[str, Any]:
        headers = API_HEADERS | {"Authorization": f"Bearer {await self._token()}"}
        if language:
            headers["Accept-Language"] = language
        try:
            async with asyncio.timeout(20):
                resp = await self._session.get(url, params=params, headers=headers)
                async with resp:
                    if resp.status == 401:
                        self._access_token = None
                        raise PSNError("Zugriff abgelaufen")
                    if resp.status in (403, 404):
                        raise PSNNotVisibleError(f"HTTP {resp.status}")
                    if resp.status != 200:
                        raise PSNError(f"HTTP {resp.status}")
                    data: dict[str, Any] = await resp.json(content_type=None)
        except (TimeoutError, aiohttp.ClientError, ValueError) as err:
            raise PSNError(str(err)) from err
        return data

    def _account(self, account_id: str | None) -> str:
        """The owner's account, or another user's (#3) read with the owner's token."""
        return account_id or self.account_id

    async def presence(self, account_id: str | None = None) -> dict[str, Any]:
        data = await self._get(
            PRESENCE_URL.format(account_id=self._account(account_id)),
            {"type": "primary", "platforms": "PS4,PS5,MOBILE_APP,PSPC", "withOwnGameTitleInfo": "true"},
        )
        return dict(data.get("basicPresence") or {})

    async def trophies(self, account_id: str | None = None) -> dict[str, Any]:
        return await self._get(TROPHY_URL.format(account_id=self._account(account_id)))

    async def latest_trophy(self, account_id: str | None = None) -> dict[str, Any]:
        """Most recently earned trophy, or {} if the account has none.

        Sony lists trophy titles newest update first, so the latest trophy sits in the first title. Three requests:
        the title list, the user's earned trophies in that title (time, rarity) and the title's texts (name, icon).
        """
        account = self._account(account_id)
        titles = await self._get(TITLES_URL.format(account_id=account), {"limit": "1", "offset": "0"})
        title = next(iter(titles.get("trophyTitles") or []), None)
        if not title or not title.get("npCommunicationId"):
            return {}
        np_id = str(title["npCommunicationId"])
        # PS5 titles use "trophy2", PS4/PS3/Vita titles "trophy"
        params = {"npServiceName": str(title.get("npServiceName") or "trophy2")}
        earned = await self._get(EARNED_URL.format(account_id=account, np_id=np_id), params)
        mine = [t for t in earned.get("trophies") or [] if t.get("earned") and t.get("earnedDateTime")]
        if not mine:
            return {}
        # ISO timestamps from Sony (all UTC, "Z") sort correctly as text
        last = max(mine, key=lambda t: str(t["earnedDateTime"]))
        texts = await self._get(TITLE_TROPHIES_URL.format(np_id=np_id), params, language=self._text_language)
        info: dict[str, Any] = next(
            (t for t in texts.get("trophies") or [] if t.get("trophyId") == last.get("trophyId")), {}
        )
        return {
            "name": info.get("trophyName"),
            "description": info.get("trophyDetail"),
            "grade": last.get("trophyType") or info.get("trophyType"),
            "game": title.get("trophyTitleName"),
            "icon_url": info.get("trophyIconUrl"),
            "earned_at": last.get("earnedDateTime"),
            "rarity": _rate(last.get("trophyEarnedRate")),
        }

    async def profile(self, account_id: str | None = None) -> dict[str, Any]:
        data = await self._get(PROFILE_URL.format(account_id=self._account(account_id)))
        return dict(data)

    async def lookup(self, online_id: str) -> tuple[str, str]:
        """Online ID -> (account ID, current online ID). PSNNotVisibleError if Sony knows no such user."""
        data = await self._get(
            LOOKUP_URL.format(online_id=quote(online_id, safe="")), {"fields": "accountId,onlineId,currentOnlineId"}
        )
        profile = data.get("profile") or {}
        account_id = str(profile.get("accountId", ""))
        if not account_id.isdigit():
            raise PSNError("no account ID in the answer")
        return account_id, str(profile.get("currentOnlineId") or profile.get("onlineId") or online_id)


def text_language(language: str) -> str:
    """Accept-Language for Sony's trophy texts from the HA language ("de", "en-GB" ...), English as fallback."""
    lang = (language or "en").replace("_", "-")
    primary = lang.split("-")[0].lower()
    return f"{lang},{primary};q=0.9,en;q=0.8" if primary != "en" else f"{lang},en;q=0.9"


def _rate(value: Any) -> float | None:
    """Sony sends the earned rate as text ("12.3")."""
    try:
        return float(value)
    except (TypeError, ValueError):
        return None
