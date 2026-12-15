from __future__ import annotations

import asyncio
import json
import logging
import math
import os
import signal
from datetime import datetime, timedelta, timezone
from enum import Enum
from pathlib import Path
from typing import Any

import aiohttp

from .calendar import Segment, Season, charging_allowed, prog5_value, window_for
from .config import AppConfig
from .decision import DecisionAction, evaluate_segment
from .executor import CommandExecutor
from .ha import EntityNotFoundError, HomeAssistantClient, parse_soc
from .mqtt import MqttCommand, MqttController
from .settings import SettingsCoordinator, SettingsError, UserSettings
from .storage import JsonStateStore
from .supervisor import SupervisorClient


LOGGER=logging.getLogger(__name__)


class MissingEntitiesError(RuntimeError):
	pass


class ControllerState(str, Enum):
	STARTING="starting"
	IDLE="idle"
	WAITING_NIGHT="waiting_night"
	WAITING_DAY="waiting_day"
	CHARGING_NIGHT="charging_night"
	CHARGING_DAY="charging_day"
	RESETTING="resetting"
	FAULT="fault"


class BatteryChargeRuntime:
	def __init__(self, config: AppConfig, home_assistant, executor: CommandExecutor, mqtt: MqttController, settings: SettingsCoordinator):
		self.config=config
		self.home_assistant=home_assistant
		self.executor=executor
		self.mqtt=mqtt
		self.settings=settings
		self.state=ControllerState.STARTING
		self.active_segment: Segment | None=None
		self.active_window=None
		self.last_valid_soc_at: datetime | None=None
		self.synced_prog5_value: str | None=None
		self.evaluate_lock=asyncio.Lock()
		self.stop_event=asyncio.Event()
		self.timer_changed=asyncio.Event()
		self.planned_start: datetime | None=None
		self.verify_charge_at: datetime | None=None

	@property
	def watched_entities(self) -> set[str]:
		entities=self.config.entities
		watched={entities.battery_soc, entities.grid_charge, *entities.capacity, *entities.charge}
		if entities.prog5_time:
			watched.add(entities.prog5_time)
		if self.config.forecast_condition_enabled and self.config.forecast_entity:
			watched.add(self.config.forecast_entity)
		return watched

	async def _sync_prog5(self, now: datetime):
		expected=prog5_value(now, self.config)
		if expected is None or self.synced_prog5_value == expected:
			return
		await self.executor.sync_prog5_time(expected)
		self.synced_prog5_value=expected

	async def initialize(self, now: datetime | None=None):
		local=(now or datetime.now(timezone.utc)).astimezone(self.config.timezone)
		LOGGER.info("Taryfa=%s, zegar=%s, ładowanie w dni wolne=%s, Prog5 Time=%s",
			self.config.tariff, "UTC+01:00" if self.config.fixed_winter_time else self.config.timezone,
			self.config.charge_on_days_off, prog5_value(local, self.config) or "pomijany")
		for segment in (Segment.NIGHT, Segment.DAY):
			window=window_for(local, segment, self.config)
			LOGGER.info("Okno %s od %s do %s, sezon SOC=%s",segment.value,window.start,window.end,window.season.value)
		self.mqtt.publish_discovery()
		self.mqtt.publish_settings(self.settings.settings)
		self.mqtt.publish_durations(None, None)
		missing=[]
		for entity_id in sorted(self.watched_entities):
			if entity_id == self.config.forecast_entity and entity_id != self.config.entities.battery_soc:
				continue
			try:
				await self.home_assistant.get_state(entity_id)
			except EntityNotFoundError:
				missing.append(entity_id)
		if missing:
			formatted="\n- ".join(missing)
			raise MissingEntitiesError(
				"Nie znaleziono skonfigurowanych encji Home Assistant. "
				"Popraw identyfikatory w zakładce Konfiguracja aplikacji:\n- "
				+formatted
			)
		await self._sync_prog5(local)
		await self._reconcile_startup(local)
		self.state=ControllerState.IDLE if self.active_segment is None else self._charging_state(self.active_segment)

	async def _forecast_blocks_night(self) -> bool:
		if not self.config.forecast_condition_enabled:
			return False
		try:
			raw=await self.home_assistant.get_state(self.config.forecast_entity)
			forecast=float(str(raw).strip().replace(",", "."))
			if not math.isfinite(forecast) or forecast < 0:
				raise ValueError("invalid energy forecast")
		except (EntityNotFoundError, ValueError, TypeError, aiohttp.ClientError, asyncio.TimeoutError) as error:
			LOGGER.warning("Prognoza %s niedostępna lub błędna (%s) - obowiązują standardowe progi SOC",self.config.forecast_entity,error)
			return False
		threshold=self.settings.settings.night_forecast_threshold
		blocked=forecast >= threshold
		LOGGER.info("Warunek nocnej prognozy: encja=%s, produkcja=%s kWh, próg=%s kWh, blokada=%s",self.config.forecast_entity,forecast,threshold,blocked)
		return blocked

	def _charging_state(self, segment: Segment) -> ControllerState:
		return ControllerState.CHARGING_NIGHT if segment is Segment.NIGHT else ControllerState.CHARGING_DAY

	def _soc_settings(self, segment: Segment, season: Season) -> tuple[float, float]:
		prefix=f"{segment.value}_{season.value}"
		settings=self.settings.settings
		return (
			float(getattr(settings, f"{prefix}_threshold")),
			float(getattr(settings, f"{prefix}_target")),
		)

	async def _segment_matches_active_settings(self, segment: Segment, now: datetime) -> bool:
		window=window_for(now, segment, self.config)
		if not window.contains(now):
			return False
		if not charging_allowed(now, self.config):
			return False
		settings=self.settings.settings
		enabled=settings.night_enabled if segment is Segment.NIGHT else settings.day_enabled
		_threshold,target=self._soc_settings(segment, window.season)
		if not enabled:
			return False
		index=0 if segment is Segment.NIGHT else 3
		capacity=await self.home_assistant.get_state(self.config.entities.capacity[index])
		charge=await self.home_assistant.get_state(self.config.entities.charge[index])
		try:
			capacity_matches=abs(float(capacity)-float(target)) <= 0.1
		except ValueError:
			capacity_matches=False
		return capacity_matches and charge.strip().lower() == self.config.active_charge_option.lower()

	async def _reconcile_startup(self, now: datetime):
		grid=(await self.home_assistant.get_state(self.config.entities.grid_charge)).strip().lower()
		if grid == "on":
			for segment in (Segment.NIGHT, Segment.DAY):
				if await self._segment_matches_active_settings(segment, now):
					self.active_segment=segment
					self.active_window=window_for(now, segment, self.config)
					self.last_valid_soc_at=now
					self.verify_charge_at=now.astimezone(timezone.utc)+timedelta(minutes=5)
					return
			await self.executor.full_reset("startup_reconciliation")
			return
		partial=False
		for entity in self.config.entities.capacity:
			try:
				partial=partial or abs(float(await self.home_assistant.get_state(entity))-self.config.reset_capacity) > 0.1
			except ValueError:
				partial=True
		for entity in self.config.entities.charge:
			partial=partial or (await self.home_assistant.get_state(entity)).strip().lower() != self.config.reset_charge_option.lower()
		if partial:
			await self.executor.full_reset("startup_partial_state")

	async def _reset(self, reason: str, mark_completed: bool=False):
		self.planned_start=None
		self.state=ControllerState.RESETTING
		window=self.active_window
		try:
			await self.executor.full_reset(reason)
		except Exception:
			self.state=ControllerState.FAULT
			raise
		if mark_completed and window is not None:
			self.settings.mark_completed(window.execution_key)
		self.active_segment=None
		self.active_window=None
		self.last_valid_soc_at=None
		self.verify_charge_at=None
		self.state=ControllerState.IDLE
		self.mqtt.publish_durations(None, None)

	async def apply_command(self, command: MqttCommand, now: datetime | None=None):
		try:
			if command.key.endswith("_enabled"):
				self.settings.apply_switch(command.key, command.value)
			else:
				self.settings.apply_number(command.key, float(command.value.replace(",", ".")))
		except (SettingsError, ValueError) as error:
			LOGGER.warning("Odrzucono komendę MQTT %s=%s: %s", command.key, command.value, error)
			self.mqtt.publish_settings(self.settings.settings)
			return
		self.mqtt.publish_settings(self.settings.settings)
		if self.active_segment is Segment.NIGHT and command.key == "night_enabled" and command.value == "OFF":
			async with self.evaluate_lock:
				if self.active_segment is Segment.NIGHT:
					await self._reset("night_disabled")
			return
		if self.active_segment is Segment.DAY and command.key == "day_enabled" and command.value == "OFF":
			async with self.evaluate_lock:
				if self.active_segment is Segment.DAY:
					await self._reset("day_disabled")
			return
		await self.evaluate(now)

	async def evaluate(self, now: datetime | None=None):
		async with self.evaluate_lock:
			local=(now or datetime.now(timezone.utc)).astimezone(self.config.timezone)
			self.planned_start=None
			if not charging_allowed(local, self.config):
				if self.active_segment is not None:
					await self._reset("non_workday")
				else:
					self.state=ControllerState.IDLE
					self.mqtt.publish_durations(None, None)
				LOGGER.info("Ładowanie nocne i dzienne zablokowane: %s jest dniem wolnym",local.date())
				return
			if self.active_window is not None and not self.active_window.contains(local):
				await self._reset("hard_stop", mark_completed=True)
				return
			await self._sync_prog5(local)
			soc=parse_soc(await self.home_assistant.get_state(self.config.entities.battery_soc))
			if self.active_segment is not None:
				if soc is None:
					if self.last_valid_soc_at is None or (local.astimezone(timezone.utc)-self.last_valid_soc_at.astimezone(timezone.utc)).total_seconds() >= self.config.soc_stale_seconds:
						await self._reset("stale_soc")
					else:
						if self.verify_charge_at is not None and local.astimezone(timezone.utc) >= self.verify_charge_at:
							self.verify_charge_at=local.astimezone(timezone.utc)+timedelta(seconds=min(30,self.config.evaluation_seconds))
							LOGGER.warning("Kontrola ustawień odłożona do czasu dostępności SOC")
						remaining=self._seconds_until(self.active_window.end, local)
						self.mqtt.publish_durations(0, remaining)
					return
				self.last_valid_soc_at=local
				settings=self.settings.settings
				threshold,target=self._soc_settings(self.active_segment, self.active_window.season)
				enabled=settings.night_enabled if self.active_segment is Segment.NIGHT else settings.day_enabled
				model=self.config.night if self.active_segment is Segment.NIGHT else self.config.day
				decision=evaluate_segment(segment=self.active_segment, now=local, window=self.active_window, soc=soc, threshold=threshold, target=target, enabled=enabled, active=True, model=model)
				if decision.action is DecisionAction.RESET:
					await self._reset(decision.reason, mark_completed=True)
				else:
					if self.verify_charge_at is None:
						self.verify_charge_at=local.astimezone(timezone.utc)+timedelta(minutes=5)
					if local.astimezone(timezone.utc) >= self.verify_charge_at:
						try:
							started=asyncio.get_running_loop().time()
							await self.executor.ensure_charge(self.active_segment,target)
							expired=asyncio.get_running_loop().time()-started
							self.verify_charge_at=local.astimezone(timezone.utc)+timedelta(seconds=300+expired)
						except Exception:
							LOGGER.exception("Nie potwierdzono ustawień aktywnego ładowania; Grid Charge awaryjnie wyłączany, sesja zatrzymana")
							self.settings.mark_completed(self.active_window.execution_key)
							self.active_segment=None
							self.active_window=None
							self.verify_charge_at=None
							self.state=ControllerState.FAULT
							self.mqtt.publish_durations(None,None)
							return
					remaining=self._seconds_until(self.active_window.end, local)
					self.mqtt.publish_durations(0, remaining)
				return
			segment=None
			day_window=window_for(local, Segment.DAY, self.config)
			night_window=window_for(local, Segment.NIGHT, self.config)
			if day_window.contains(local):
				segment=Segment.DAY
				window=day_window
			elif night_window.contains(local):
				segment=Segment.NIGHT
				window=night_window
			else:
				self.state=ControllerState.IDLE
				self.mqtt.publish_durations(None, None)
				return
			if window.execution_key in self.settings.completed:
				self.state=ControllerState.IDLE
				self.mqtt.publish_durations(None, None)
				return
			settings=self.settings.settings
			threshold,target=self._soc_settings(segment, window.season)
			enabled=settings.night_enabled if segment is Segment.NIGHT else settings.day_enabled
			model=self.config.night if segment is Segment.NIGHT else self.config.day
			decision=evaluate_segment(segment=segment, now=local, window=window, soc=soc, threshold=threshold, target=target, enabled=enabled, active=False, model=model)
			if segment is Segment.NIGHT and decision.action in (DecisionAction.START, DecisionAction.WAIT) and await self._forecast_blocks_night():
				LOGGER.info("Ładowanie nocne wstrzymane przez prognozę, SOC=%s, próg SOC=%s, cel=%s",soc,threshold,target)
				self.state=ControllerState.WAITING_NIGHT
				self.mqtt.publish_durations(None, None)
				return
			LOGGER.info("Decyzja %s: %s, SOC=%s, próg=%s, cel=%s", segment.value, decision.action.value, soc, threshold, target)
			if decision.action is DecisionAction.START:
				started=asyncio.get_running_loop().time()
				await self.executor.start_charge(segment, target)
				expired=asyncio.get_running_loop().time()-started
				self.verify_charge_at=local.astimezone(timezone.utc)+timedelta(seconds=300+expired)
				LOGGER.info("Zaplanowano kontrolę trzech ustawień ładowania za 5 min: %s",self.verify_charge_at.isoformat())
				self.active_segment=segment
				self.active_window=window
				self.timer_changed.set()
				self.last_valid_soc_at=local
				self.state=self._charging_state(segment)
				self.mqtt.publish_durations(0, self._seconds_until(window.end, local))
			elif decision.action is DecisionAction.WAIT:
				self.planned_start=decision.start_at
				self.timer_changed.set()
				self.state=ControllerState.WAITING_NIGHT if segment is Segment.NIGHT else ControllerState.WAITING_DAY
				starts=self._seconds_until(decision.start_at, local)
				ends=self._seconds_until(window.end, local)
				self.mqtt.publish_durations(starts, ends)
			else:
				self.state=ControllerState.IDLE
				self.mqtt.publish_durations(None, None)

	async def _websocket_loop(self):
		while not self.stop_event.is_set():
			try:
				async for event in self.home_assistant.state_events(self.watched_entities):
					await self.evaluate()
			except asyncio.CancelledError:
				raise
			except Exception as error:
				LOGGER.warning("Rozłączono zdarzenia Home Assistant: %s", error)
				await asyncio.sleep(5)

	async def _command_loop(self):
		while not self.stop_event.is_set():
			command=await self.mqtt.commands.get()
			try:
				await self.apply_command(command)
			except asyncio.CancelledError:
				raise
			except Exception as error:
				LOGGER.exception("Błąd obsługi komendy MQTT %s: %s", command.key, error)

	async def _timer_loop(self):
		first=True
		while not self.stop_event.is_set():
			self.timer_changed.clear()
			delay=0 if first else self.next_delay(datetime.now(timezone.utc))
			first=False
			try:
				await asyncio.wait_for(self.timer_changed.wait(), timeout=delay)
			except asyncio.TimeoutError:
				try:
					await self.evaluate()
				except asyncio.CancelledError:
					raise
				except Exception as error:
					LOGGER.exception("Błąd okresowej oceny: %s", error)
					await asyncio.sleep(5)

	@staticmethod
	def _seconds_until(end: datetime, now: datetime) -> int:
		return max(0, int((end.astimezone(timezone.utc)-now.astimezone(timezone.utc)).total_seconds()))

	def next_delay(self, now: datetime) -> float:
		delay=float(self.config.evaluation_seconds)
		utc=now.astimezone(timezone.utc)
		for deadline in (self.verify_charge_at, self.planned_start):
			if deadline is not None:
				delay=min(delay,(deadline.astimezone(timezone.utc)-utc).total_seconds())
		local=now.astimezone(self.config.timezone)
		midnight=local.replace(hour=0, minute=0, second=0, microsecond=0)+timedelta(days=1)
		delay=min(delay,(midnight.astimezone(timezone.utc)-utc).total_seconds())
		if self.active_window is not None:
			delay=min(delay,(self.active_window.end.astimezone(timezone.utc)-utc).total_seconds())
		elif charging_allowed(local, self.config):
			for segment in (Segment.DAY, Segment.NIGHT):
				start=window_for(local,segment,self.config).start.astimezone(timezone.utc)
				if start > utc:
					delay=min(delay,(start-utc).total_seconds())
		return max(0.1, delay)

	async def run(self):
		await self.initialize()
		tasks=[asyncio.create_task(self._websocket_loop()), asyncio.create_task(self._command_loop()), asyncio.create_task(self._timer_loop())]
		await self.stop_event.wait()
		for task in tasks:
			task.cancel()
		await asyncio.gather(*tasks, return_exceptions=True)
		self.mqtt.close()


def load_options_file(path: Path=Path("/data/options.json")) -> dict[str, Any]:
	value=json.loads(path.read_text(encoding="utf-8"))
	if not isinstance(value, dict):
		raise ValueError("Options root must be an object")
	return value


async def async_main():
	token=os.environ.get("SUPERVISOR_TOKEN", "")
	if not token:
		raise RuntimeError("SUPERVISOR_TOKEN is missing")
	async with aiohttp.ClientSession() as session:
		supervisor=SupervisorClient(session, token)
		try:
			info=await supervisor.get_self_info()
			options=info.get("options") or load_options_file()
		except Exception:
			options=load_options_file()
		config=AppConfig.from_options(options)
		logging.basicConfig(level=getattr(logging, config.log_level, logging.INFO), format="%(asctime)s %(levelname)s %(name)s: %(message)s")
		store=JsonStateStore(Path("/data/battery-charge-controller-state.json"))
		stored=store.load()
		settings=UserSettings.from_dict(stored.get("settings", {}))
		coordinator=SettingsCoordinator(store, settings, set(stored.get("completed", [])))
		home_assistant=HomeAssistantClient(session, token)
		executor=CommandExecutor(home_assistant, config)
		commands=asyncio.Queue()
		mqtt=MqttController(await supervisor.mqtt_service(), config.mqtt_base_topic, config.mqtt_discovery_prefix, config.device_name, asyncio.get_running_loop(), commands, config.forecast_condition_enabled)
		mqtt.connect()
		runtime=BatteryChargeRuntime(config, home_assistant, executor, mqtt, coordinator)
		loop=asyncio.get_running_loop()
		for sig in (signal.SIGTERM, signal.SIGINT):
			try:
				loop.add_signal_handler(sig, runtime.stop_event.set)
			except NotImplementedError:
				pass
		await runtime.run()


def main():
	asyncio.run(async_main())
