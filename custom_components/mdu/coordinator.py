"""Data coordinator for Montana-Dakota Utilities."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta
import logging
from typing import Any

from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.models import (
    StatisticData,
    StatisticMeanType,
    StatisticMetaData,
)
from homeassistant.components.recorder.statistics import (
    async_add_external_statistics,
    get_last_statistics,
    statistics_during_period,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import (
    Bill,
    MDUAccount,
    MDUClient,
    MonthlyUsage,
    Payment,
    ServiceAgreement,
    UsageHistory,
)
from .const import (
    CONF_ACCOUNT_ID,
    CONF_TRUSTED_COOKIES,
    DOMAIN,
    KWH_PER_DEKATHERM,
    KWH_PER_THERM,
    RETRY_INTERVAL,
    UNIT_DEKATHERM,
    UNIT_KWH,
    UPDATE_INTERVAL,
)
from .exceptions import MDUAuthenticationError, MDUError, MDUMfaRequired

_LOGGER = logging.getLogger(__name__)

GJ_PER_KWH = 0.0036

# The last figures read from the portal, kept so setup doesn't wait on it.
CACHE_VERSION = 1


@dataclass
class MDUData:
    """Everything one refresh read from the portal."""

    account: MDUAccount
    usage: dict[str, UsageHistory] = field(default_factory=dict)


def data_to_dict(data: MDUData) -> dict[str, Any]:
    """Return MDUData as JSON-friendly values (dates as ISO strings)."""
    return _jsonable(asdict(data))


def _jsonable(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: _jsonable(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_jsonable(item) for item in value]
    if isinstance(value, date):
        return value.isoformat()
    return value


def _date(value: str | None) -> date | None:
    return date.fromisoformat(value) if value else None


def data_from_dict(raw: dict[str, Any]) -> MDUData:
    """Rebuild MDUData from data_to_dict's output."""
    account = dict(raw["account"])
    account["bills"] = [
        Bill(
            **{
                **bill,
                "bill_date": _date(bill["bill_date"]),
                "due_date": _date(bill.get("due_date")),
            }
        )
        for bill in account.get("bills", [])
    ]
    account["payments"] = [
        Payment(**{**payment, "payment_date": _date(payment["payment_date"])})
        for payment in account.get("payments", [])
    ]
    account["service_agreements"] = [
        ServiceAgreement(**agreement)
        for agreement in account.get("service_agreements", [])
    ]
    usage = {}
    for key, history in raw.get("usage", {}).items():
        usage[key] = UsageHistory(
            **{
                **history,
                "service_agreement": ServiceAgreement(**history["service_agreement"]),
                "months": [
                    MonthlyUsage(month=_date(m["month"]), value=m["value"])
                    for m in history["months"]
                ],
            }
        )
    return MDUData(account=MDUAccount(**account), usage=usage)


def to_native(history: UsageHistory, value: float) -> float:
    """Convert a portal value to the unit the sensors and statistics use.

    Electric stays in kWh. Gas is converted from dekatherms or therms to GJ,
    an energy unit Home Assistant's gas tracking accepts (1 Dk ≈ 1.055 GJ).
    """
    if history.unit == UNIT_KWH:
        return value
    kwh = value * (
        KWH_PER_DEKATHERM if history.unit == UNIT_DEKATHERM else KWH_PER_THERM
    )
    return round(kwh * GJ_PER_KWH, 4)


def cost_statistic_id(account_id: str) -> str:
    return f"{DOMAIN}:{account_id}_bill_cost".lower()


def statistic_id(account_id: str, history: UsageHistory) -> str:
    kind = "gas" if history.is_gas else "electric"
    sa = history.service_agreement
    return f"{DOMAIN}:{account_id}_{sa.sa_id}_{kind}_usage".lower()


class MDUCoordinator(DataUpdateCoordinator[MDUData]):
    """Signs in, reads the account and its usage, and records statistics."""

    config_entry: ConfigEntry

    def __init__(
        self, hass: HomeAssistant, entry: ConfigEntry, client: MDUClient
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            # Logged on every refresh, so not the account number.
            name=f"{DOMAIN}_{entry.entry_id}",
            update_interval=UPDATE_INTERVAL,
            # MDUData compares by value: a refresh that brings back the same
            # figures doesn't rewrite every entity's state.
            always_update=False,
        )
        self.client = client
        self.account_id: str = entry.data[CONF_ACCOUNT_ID]
        self._cache: Store[dict[str, Any]] = Store(
            hass, CACHE_VERSION, f"{DOMAIN}.{entry.entry_id}"
        )

    async def async_load_cached(self) -> MDUData | None:
        """Return the figures saved by the last successful refresh, if any."""
        try:
            raw = await self._cache.async_load()
            return data_from_dict(raw) if raw else None
        except Exception:  # noqa: BLE001 - an unreadable cache is just ignored
            _LOGGER.debug("Ignoring the saved MDU figures", exc_info=True)
            return None

    async def _async_update_data(self) -> MDUData:
        try:
            data = await self._fetch()
        except (MDUAuthenticationError, MDUMfaRequired) as err:
            # A password change, or MDU no longer trusting this client, needs
            # the user: reauth asks for the password and, if MDU wants one,
            # a security code.
            raise ConfigEntryAuthFailed(str(err)) from err
        except MDUError as err:
            # Try again sooner than the usual twelve hours.
            self.update_interval = RETRY_INTERVAL
            raise UpdateFailed(f"Error talking to MDU: {err}") from err
        finally:
            await self.client.logout()

        self.update_interval = UPDATE_INTERVAL
        self._save_trusted_cookies()
        if data == self.data:
            # Same figures as the last refresh: the statistics already hold
            # them, so skip reading and rewriting them.
            return data
        for history in data.usage.values():
            await self._insert_usage_statistics(history)
        await self._insert_cost_statistics(data.account)
        await self._cache.async_save(data_to_dict(data))
        return data

    async def _fetch(self) -> MDUData:
        # Start every refresh from a clean session, keeping only the cookies
        # that mark this client as a trusted device.
        self.client.clear_session()
        await self.client.login()
        await self.client.select_account(self.account_id)
        account = await self.client.get_account()

        usage: dict[str, UsageHistory] = {}
        for agreement in account.service_agreements:
            if not agreement.active:
                _LOGGER.debug(
                    "Skipping closed service %s (%s)",
                    agreement.log_name,
                    agreement.status,
                )
                continue
            try:
                history = await self.client.get_usage(
                    agreement, today=dt_util.now().date()
                )
            except MDUError as err:
                _LOGGER.warning(
                    "Could not read usage for service %s: %s", agreement.log_name, err
                )
                continue
            if history is not None and history.months:
                usage[agreement.key] = history
        return MDUData(account=account, usage=usage)

    def _save_trusted_cookies(self) -> None:
        cookies = self.client.export_trusted_cookies()
        if cookies and cookies != self.config_entry.data.get(CONF_TRUSTED_COOKIES):
            self.hass.config_entries.async_update_entry(
                self.config_entry,
                data={**self.config_entry.data, CONF_TRUSTED_COOKIES: cookies},
            )

    async def _insert_usage_statistics(self, history: UsageHistory) -> None:
        """Record a service's monthly usage for the Energy dashboard."""
        kind = "Gas" if history.is_gas else "Electric"
        await self._write_monthly(
            statistic_id(self.account_id, history),
            f"MDU {kind} usage {self.account_id} {history.service_agreement.sa_id}",
            "GJ" if history.is_gas else "kWh",
            "energy",
            [(m.month, to_native(history, m.value)) for m in history.months],
        )

    async def _insert_cost_statistics(self, account: MDUAccount) -> None:
        """Record each bill's amount, by the month it was billed, as a cost statistic.

        The Energy dashboard can use it as the cost of the account's usage.
        Bills cover everything on the account, so for an account with both
        electric and gas service this is their combined cost.
        """
        monthly: dict[date, float] = {}
        for bill in account.bills:
            if bill.amount is None:
                continue
            month = bill.bill_date.replace(day=1)
            monthly[month] = monthly.get(month, 0.0) + bill.amount
        if not monthly:
            return
        await self._write_monthly(
            cost_statistic_id(self.account_id),
            f"MDU bill cost {self.account_id}",
            "USD",
            None,
            sorted(monthly.items()),
        )

    async def _write_monthly(
        self,
        stat_id: str,
        name: str,
        unit: str,
        unit_class: str | None,
        values: list[tuple[date, float]],
    ) -> None:
        """Write one statistic row per month, at local midnight on the 1st.

        MDU only publishes whole months. The months it returns are rewritten
        on every refresh; the running sum continues from what is already
        recorded before the earliest of them, so months that have dropped out
        of MDU's window stay counted.
        """
        if not values:
            return
        first_start = _month_start(values[0][0])

        recorder = get_instance(self.hass)
        existing = await recorder.async_add_executor_job(
            statistics_during_period,
            self.hass,
            first_start,
            first_start + timedelta(hours=1),
            {stat_id},
            "hour",
            None,
            {"sum", "state"},
        )
        rows = existing.get(stat_id) or []
        if rows and rows[0].get("sum") is not None:
            base = (rows[0]["sum"] or 0) - (rows[0].get("state") or 0)
        else:
            last = await recorder.async_add_executor_job(
                get_last_statistics, self.hass, 1, stat_id, True, {"sum"}
            )
            last_rows = last.get(stat_id) or []
            base = 0.0
            if last_rows and last_rows[0]["start"] < first_start.timestamp():
                base = last_rows[0].get("sum") or 0.0

        total = base
        statistics: list[StatisticData] = []
        for month, value in values:
            total += value
            statistics.append(
                StatisticData(
                    start=_month_start(month), state=value, sum=round(total, 4)
                )
            )

        metadata = StatisticMetaData(
            has_sum=True,
            mean_type=StatisticMeanType.NONE,
            name=name,
            source=DOMAIN,
            statistic_id=stat_id,
            unit_class=unit_class,
            unit_of_measurement=unit,
        )
        # The statistic id holds the account and service numbers: not logged.
        _LOGGER.debug("Writing %d monthly statistics in %s", len(statistics), unit)
        async_add_external_statistics(self.hass, metadata, statistics)


def _month_start(month: date) -> datetime:
    return dt_util.start_of_local_day(month)
