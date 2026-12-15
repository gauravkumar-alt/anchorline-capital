"""Alpaca PAPER trading client. Refuses to operate against any non-paper endpoint."""
from __future__ import annotations

import time
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

import httpx

from ..settings import ALPACA_DATA_URL, PAPER_TRADING_HOST, get_settings


class PaperModeError(RuntimeError):
    """Raised whenever paper trading cannot be verified. Trading must stop."""


class BrokerError(RuntimeError):
    def __init__(self, message: str, status: Optional[int] = None, payload: Any = None):
        super().__init__(message)
        self.status = status
        self.payload = payload


class BrokerTimeout(BrokerError):
    pass


def assert_paper_url(url: str) -> None:
    p = urlparse(url)
    if p.scheme != "https" or p.hostname != PAPER_TRADING_HOST:
        raise PaperModeError(f"Refusing non-paper Alpaca endpoint: {p.hostname!r}")


class AlpacaClient:
    def __init__(self, key_id: Optional[str] = None, secret: Optional[str] = None,
                 base_url: Optional[str] = None, data_feed: Optional[str] = None,
                 transport: Optional[httpx.BaseTransport] = None):
        s = get_settings()
        self.base_url = (base_url or s.alpaca_base_url).rstrip("/")
        if self.base_url.endswith("/v2"):  # the Alpaca dashboard shows the endpoint with /v2; paths add it
            self.base_url = self.base_url[:-3]
        assert_paper_url(self.base_url)
        self.key_id = key_id or s.alpaca_key_id
        self.secret = secret or s.alpaca_secret_key
        if not self.key_id or not self.secret:
            raise PaperModeError("Alpaca paper credentials are not configured")
        if self.key_id.startswith("AK"):
            # Alpaca live keys start with AK, paper keys with PK.
            raise PaperModeError("Configured Alpaca key looks like a LIVE key (AK...). Refusing.")
        self.data_feed = data_feed or s.alpaca_data_feed
        headers = {"APCA-API-KEY-ID": self.key_id, "APCA-API-SECRET-KEY": self.secret}
        self._http = httpx.Client(headers=headers, timeout=httpx.Timeout(15.0, connect=10.0), transport=transport)
        self.calls = 0

    # -- low level ---------------------------------------------------------
    def _req(self, method: str, url: str, retries: int = 2, **kw) -> Any:
        last: Optional[Exception] = None
        for attempt in range(retries + 1):
            try:
                self.calls += 1
                r = self._http.request(method, url, **kw)
            except (httpx.TimeoutException, httpx.NetworkError) as e:
                last = BrokerTimeout(f"{method} {urlparse(url).path} timed out: {e.__class__.__name__}")
                if method != "GET":  # never blindly retry a POST: caller reconciles via client_order_id
                    raise last
                time.sleep(min(2 ** attempt, 4))
                continue
            if r.status_code == 429 or r.status_code >= 500:
                last = BrokerError(f"{method} {urlparse(url).path} -> {r.status_code}", r.status_code, r.text[:500])
                if method != "GET":
                    raise last
                time.sleep(min(2 ** attempt, 4))
                continue
            if r.status_code == 404:
                return None
            if r.status_code >= 400:
                try:
                    payload = r.json()
                except Exception:
                    payload = r.text[:500]
                raise BrokerError(f"{method} {urlparse(url).path} -> {r.status_code}: {payload}", r.status_code, payload)
            if r.status_code == 204 or not r.content:
                return {}
            return r.json()
        raise last  # type: ignore[misc]

    def _t(self, method: str, path: str, **kw) -> Any:
        return self._req(method, f"{self.base_url}{path}", **kw)

    def _d(self, path: str, **kw) -> Any:
        return self._req("GET", f"{ALPACA_DATA_URL}{path}", **kw)

    # -- trading API -------------------------------------------------------
    def verify_paper_account(self) -> Dict[str, Any]:
        assert_paper_url(self.base_url)
        acct = self._t("GET", "/v2/account")
        if not acct:
            raise PaperModeError(f"Could not read Alpaca account at {self.base_url}/v2/account (404)")
        if acct.get("status") != "ACTIVE":
            raise PaperModeError(f"Alpaca account status is {acct.get('status')}")
        if acct.get("trading_blocked") or acct.get("account_blocked"):
            raise PaperModeError("Alpaca account is blocked")
        return acct

    def account(self) -> Dict[str, Any]:
        return self._t("GET", "/v2/account")

    def clock(self) -> Dict[str, Any]:
        return self._t("GET", "/v2/clock")

    def calendar(self, start: str, end: str) -> List[Dict[str, Any]]:
        return self._t("GET", "/v2/calendar", params={"start": start, "end": end}) or []

    def positions(self) -> List[Dict[str, Any]]:
        return self._t("GET", "/v2/positions") or []

    def open_orders(self) -> List[Dict[str, Any]]:
        return self._t("GET", "/v2/orders", params={"status": "open", "limit": 500}) or []

    def asset(self, symbol: str) -> Optional[Dict[str, Any]]:
        return self._t("GET", f"/v2/assets/{symbol}")

    def submit_order(self, **order: Any) -> Dict[str, Any]:
        return self._t("POST", "/v2/orders", json=order)

    def get_order(self, broker_id: str) -> Optional[Dict[str, Any]]:
        return self._t("GET", f"/v2/orders/{broker_id}")

    def get_order_by_client_id(self, client_order_id: str) -> Optional[Dict[str, Any]]:
        return self._t("GET", "/v2/orders:by_client_order_id", params={"client_order_id": client_order_id})

    def cancel_order(self, broker_id: str) -> None:
        self._t("DELETE", f"/v2/orders/{broker_id}")

    def fill_activities(self, after_iso: Optional[str] = None) -> List[Dict[str, Any]]:
        params = {"direction": "asc", "page_size": 100}
        if after_iso:
            params["after"] = after_iso
        return self._t("GET", "/v2/account/activities/FILL", params=params) or []

    def portfolio_history(self, period: str = "1M", timeframe: str = "1D") -> Dict[str, Any]:
        return self._t("GET", "/v2/account/portfolio/history", params={"period": period, "timeframe": timeframe}) or {}

    # -- market data -------------------------------------------------------
    def snapshot(self, symbol: str) -> Optional[Dict[str, Any]]:
        return self._d(f"/v2/stocks/{symbol}/snapshot", params={"feed": self.data_feed})

    def daily_bars(self, symbol: str, start_iso: str, limit: int = 30) -> List[Dict[str, Any]]:
        data = self._d(f"/v2/stocks/{symbol}/bars",
                       params={"timeframe": "1Day", "start": start_iso, "limit": limit,
                               "feed": self.data_feed, "adjustment": "raw"})
        return (data or {}).get("bars") or []
