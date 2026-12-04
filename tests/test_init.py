"""Tests for setup, sensors and statistics."""

from datetime import date
from unittest.mock import AsyncMock, MagicMock, patch

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)

from custom_components.mdu.api import parse_account, parse_usage
from custom_components.mdu.const import DOMAIN
from custom_components.mdu.exceptions import MDUConnectionError, MDUMfaRequired
from homeassistant.components.recorder.statistics import statistics_during_period
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .conftest import load_fixture

TODAY = date(2026, 10, 9)


@pytest.fixture
def entry(hass: HomeAssistant) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="1234567890",
        title="MDU 1234567890 – Home",
        data={
            "username": "someone",
            "password": "hunter2",
            "account_id": "1234567890",
            "trusted_cookies": {},
        },
    )
    entry.add_to_hass(hass)
    return entry


@pytest.fixture
def client():
    account = parse_account(load_fixture("session_user.json")["selectedAccount"])
    electric, gas, _closed = account.service_agreements
    usage = {
        electric.sa_id: parse_usage(
            electric, load_fixture("usage_electric.json")["object"], TODAY
        ),
        gas.sa_id: parse_usage(gas, load_fixture("usage_gas.json")["object"], TODAY),
    }
    client = MagicMock()
    client.base_url = "https://customer.montana-dakota.com"
    client.login = AsyncMock()
    client.logout = AsyncMock()
    client.close = AsyncMock()
    client.select_account = AsyncMock()
    client.get_account = AsyncMock(return_value=account)
    client.get_usage = AsyncMock(side_effect=lambda sa, **_: usage[sa.sa_id])
    client.export_trusted_cookies = MagicMock(return_value={})
    with patch("custom_components.mdu.create_client", return_value=client):
        yield client


async def test_setup_creates_sensors_and_statistics(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    client: MagicMock,
    freezer: FrozenDateTimeFactory,
) -> None:
    freezer.move_to("2026-10-09 12:00:00-05:00")
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED

    assert hass.states.get("sensor.mdu_home_account_balance").state == "0.0"
    assert hass.states.get("sensor.mdu_home_amount_due").state == "48.75"
    assert hass.states.get("sensor.mdu_home_last_bill_amount").state == "48.75"
    assert hass.states.get("sensor.mdu_home_due_date").state == "2026-10-02"
    assert hass.states.get("sensor.mdu_home_last_payment_amount").state == "48.75"
    assert hass.states.get("sensor.mdu_home_last_payment_date").state == "2026-10-01"
    assert hass.states.get("binary_sensor.mdu_home_autopay").state == "on"
    assert hass.states.get("binary_sensor.mdu_home_budget_pay").state == "off"

    # The closed service is skipped: no usage request, no sensor.
    assert {call.args[0].sa_id for call in client.get_usage.await_args_list} == {
        "5550001",
        "5550002",
    }

    electric = hass.states.get("sensor.mdu_home_electric_usage_last_month")
    assert electric.state == "830.0"
    assert electric.attributes["billing_month"] == "2026-09"
    assert electric.attributes["same_month_last_year"] == 800

    gas = hass.states.get("sensor.mdu_home_gas_usage_last_month")
    assert gas.attributes["unit_of_measurement"] == "GJ"
    assert gas.attributes["source_value"] == 2.0
    assert gas.attributes["source_unit"] == "Dk"
    assert float(gas.state) == pytest.approx(2.0 * 1.05506, rel=1e-3)

    await async_wait_recording_done(hass)
    stat_id = "mdu:1234567890_5550001_electric_usage"
    stats = await hass.async_add_executor_job(
        statistics_during_period,
        hass,
        dt_util.as_utc(dt_util.parse_datetime("2020-01-01T00:00:00+00:00")),
        None,
        {stat_id},
        "hour",
        None,
        {"state", "sum"},
    )
    rows = stats[stat_id]
    assert len(rows) == 21
    assert rows[-1]["state"] == 830
    assert rows[-1]["sum"] == pytest.approx(sum(r["state"] for r in rows))

    # A second refresh rewrites the same months without double counting.
    await entry.runtime_data.async_refresh()
    await async_wait_recording_done(hass)
    stats = await hass.async_add_executor_job(
        statistics_during_period,
        hass,
        dt_util.as_utc(dt_util.parse_datetime("2020-01-01T00:00:00+00:00")),
        None,
        {stat_id},
        "hour",
        None,
        {"state", "sum"},
    )
    assert stats[stat_id][-1]["sum"] == pytest.approx(rows[-1]["sum"])
    client.logout.assert_awaited()

    cost_id = "mdu:1234567890_bill_cost"
    cost = await hass.async_add_executor_job(
        statistics_during_period,
        hass,
        dt_util.as_utc(dt_util.parse_datetime("2020-01-01T00:00:00+00:00")),
        None,
        {cost_id},
        "hour",
        None,
        {"state", "sum"},
    )
    assert [row["state"] for row in cost[cost_id]] == [61.2, 48.75]
    assert cost[cost_id][-1]["sum"] == pytest.approx(109.95)
    assert (
        hass.states.get("sensor.mdu_home_last_bill_amount").attributes["statistic_id"]
        == cost_id
    )


async def test_diagnostics_are_redacted(
    hass: HomeAssistant, entry: MockConfigEntry, client: MagicMock
) -> None:
    import json

    from custom_components.mdu.diagnostics import async_get_config_entry_diagnostics

    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    result = await async_get_config_entry_diagnostics(hass, entry)
    text = json.dumps(result)  # must be plain JSON
    for secret in ("hunter2", "someone", "1234567890", "5550001", "7770001", "MAIN ST"):
        assert secret not in text
    assert result["account"]["bills"][-1]["amount"] == 48.75
    assert result["account"]["bills"][-1]["bill_date"] == "2026-09-10"


async def test_mfa_required_starts_reauth(
    hass: HomeAssistant, entry: MockConfigEntry, client: MagicMock
) -> None:
    client.login.side_effect = MDUMfaRequired
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_ERROR
    flows = hass.config_entries.flow.async_progress()
    assert [f["context"]["source"] for f in flows] == ["reauth"]


async def test_connection_error_retries(
    hass: HomeAssistant, entry: MockConfigEntry, client: MagicMock
) -> None:
    client.login.side_effect = MDUConnectionError
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_RETRY
    client.close.assert_awaited()


async def test_unload(
    hass: HomeAssistant, entry: MockConfigEntry, client: MagicMock
) -> None:
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert entry.state is ConfigEntryState.NOT_LOADED
    client.close.assert_awaited()


async def test_usage_sensor_added_when_service_is_read_later(
    hass: HomeAssistant, entry: MockConfigEntry, client: MagicMock
) -> None:
    """A service whose usage failed at setup gets its sensor once it's read."""
    read = client.get_usage.side_effect

    def gas_fails(sa, **kwargs):
        if sa.sa_id == "5550002":
            raise MDUConnectionError("busy")
        return read(sa, **kwargs)

    client.get_usage.side_effect = gas_fails
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get("sensor.mdu_home_electric_usage_last_month")
    assert hass.states.get("sensor.mdu_home_gas_usage_last_month") is None

    client.get_usage.side_effect = read
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    gas = hass.states.get("sensor.mdu_home_gas_usage_last_month")
    assert gas is not None
    assert gas.attributes["source_value"] == 2.0
    # The electric sensor isn't added twice.
    assert len(hass.states.async_entity_ids("sensor")) == 9


async def test_unchanged_refresh_skips_writes(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    client: MagicMock,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A refresh with the same figures rewrites no statistics or states."""
    freezer.move_to("2026-10-09 12:00:00-05:00")
    with patch(
        "custom_components.mdu.coordinator.async_add_external_statistics"
    ) as add_stats:
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        written = add_stats.call_count
        assert written == 3  # electric, gas and bill cost
        before = hass.states.get("sensor.mdu_home_account_balance").last_reported

        freezer.tick(60)
        await entry.runtime_data.async_refresh()
        await hass.async_block_till_done()
        assert add_stats.call_count == written
        assert (
            hass.states.get("sensor.mdu_home_account_balance").last_reported == before
        )

        # New figures are written as before.
        account = parse_account(load_fixture("session_user.json")["selectedAccount"])
        account.account_balance = 12.5
        client.get_account.return_value = account
        await entry.runtime_data.async_refresh()
        await hass.async_block_till_done()
        assert add_stats.call_count == written * 2
        assert hass.states.get("sensor.mdu_home_account_balance").state == "12.5"


async def test_service_numbers_stay_out_of_the_logs(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    client: MagicMock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Service agreement, premise and account numbers aren't written to the log
    (diagnostics redact them too)."""
    caplog.set_level("DEBUG", logger="custom_components.mdu")
    read = client.get_usage.side_effect

    def gas_fails(sa, **kwargs):
        if sa.sa_id == "5550002":
            raise MDUConnectionError("busy")
        return read(sa, **kwargs)

    client.get_usage.side_effect = gas_fails
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    await async_wait_recording_done(hass)
    ours = "\n".join(
        r.getMessage()
        for r in caplog.records
        if r.name.startswith("custom_components.mdu")
    )
    assert "Could not read usage" in ours  # the failure was logged
    account = parse_account(load_fixture("session_user.json")["selectedAccount"])
    private = {"1234567890"}
    for sa in account.service_agreements:
        private |= {sa.sa_id, sa.premise_id}
    for number in private:
        assert number not in ours
