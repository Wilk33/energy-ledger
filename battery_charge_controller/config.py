from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


class ConfigurationError(ValueError):
	pass


@dataclass(frozen=True, order=True)
class ClockTime:
	hour: int
	minute: int

	@classmethod
	def parse(cls, value: str) -> "ClockTime":
		try:
			parts=str(value).split(":")
			if len(parts) != 2:
				raise ValueError
			hour,minute=(int(part) for part in parts)
		except (TypeError, ValueError) as error:
			raise ConfigurationError(f"Invalid time: {value}") from error
		if not 0 <= hour <= 23 or not 0 <= minute <= 59:
			raise ConfigurationError(f"Invalid time: {value}")
		return cls(hour, minute)

	@property
	def minutes(self) -> int:
		return self.hour*60+self.minute

	def __str__(self) -> str:
		return f"{self.hour:02d}:{self.minute:02d}"


@dataclass(frozen=True, order=True)
class MonthDay:
	month: int
	day: int

	@classmethod
	def parse(cls, value: str) -> "MonthDay":
		try:
			parts=str(value).split("-")
			if len(parts) != 2:
				raise ValueError
			month,day=(int(part) for part in parts)
		except (TypeError, ValueError) as error:
			raise ConfigurationError(f"Invalid month-day: {value}") from error
		try:
			date(2000, month, day)
		except ValueError as error:
			raise ConfigurationError(f"Invalid month-day: {value}") from error
		return cls(month, day)


@dataclass(frozen=True)
class EntityMap:
	battery_soc: str
	capacity: tuple[str, str, str, str, str, str]
	charge: tuple[str, str, str, str, str, str]
	grid_charge: str
	prog5_time: str | None


@dataclass(frozen=True)
class ChargeModel:
	full_charge_minutes: float
	reference_soc_range: float
	safety_minutes: float


def _entity(options: dict[str, Any], key: str, domain: str) -> str:
	value=str(options.get(key, "")).strip()
	if not value.startswith(f"{domain}.") or len(value) <= len(domain)+1:
		raise ConfigurationError(f"Option {key} must contain a {domain} entity id")
	return value


def _number(options: dict[str, Any], key: str, default: float, minimum: float=0) -> float:
	try:
		value=float(options.get(key, default))
	except (TypeError, ValueError) as error:
		raise ConfigurationError(f"Option {key} must be a number") from error
	if value < minimum:
		raise ConfigurationError(f"Option {key} must be at least {minimum}")
	return value


def _integer(options: dict[str, Any], key: str, default: int, minimum: int=0) -> int:
	try:
		value=int(options.get(key, default))
	except (TypeError, ValueError) as error:
		raise ConfigurationError(f"Option {key} must be an integer") from error
	if value < minimum:
		raise ConfigurationError(f"Option {key} must be at least {minimum}")
	return value


def _schedule(options: dict[str, Any], tariff: str) -> dict[str, Any]:
	# TAURON 2026. Stop five minutes before each peak to allow time for reset.
	if tariff in ("G12", "G12w"):
		return {
			"night_start": "22:00", "night_end": "05:55",
			"summer_day_start": "13:00", "summer_day_end": "14:55",
			"winter_day_start": "13:00", "winter_day_end": "14:55",
		}
	if tariff == "G13":
		return {
			"night_start": "22:00", "winter_night_start": "21:00", "night_end": "06:55",
			"summer_day_start": "13:00", "summer_day_end": "18:55", "summer_prog5_time": "19:00",
			"winter_day_start": "13:00", "winter_day_end": "15:55", "winter_prog5_time": "16:00",
		}
	if tariff == "G11":
		return {
			**options,
			"summer_day_start": options.get("winter_day_start", "13:10"),
			"summer_day_end": options.get("winter_day_end", "15:55"),
		}
	return options


@dataclass(frozen=True)
class AppConfig:
	entities: EntityMap
	tariff: str
	charge_on_days_off: bool
	fixed_winter_time: bool
	timezone: ZoneInfo
	summer_start: MonthDay
	winter_start: MonthDay
	night_start: ClockTime
	winter_night_start: ClockTime
	night_end: ClockTime
	summer_day_start: ClockTime
	summer_day_end: ClockTime
	summer_prog5_time: ClockTime | None
	winter_day_start: ClockTime
	winter_day_end: ClockTime
	winter_prog5_time: ClockTime | None
	night: ChargeModel
	day: ChargeModel
	evaluation_seconds: int
	soc_stale_seconds: int
	verify_delay_seconds: float
	verify_timeout_seconds: float
	verify_poll_seconds: float
	verified_mismatch_retries: int
	reset_capacity: float
	active_charge_option: str
	reset_charge_option: str
	mqtt_base_topic: str
	mqtt_discovery_prefix: str
	device_name: str
	log_level: str
	forecast_condition_enabled: bool=False
	forecast_entity: str | None=None

	@classmethod
	def from_options(cls, options: dict[str, Any]) -> "AppConfig":
		tariff=options.get("tariff", "manual")
		if tariff not in ("G11", "G12", "G12w", "G13", "manual"):
			raise ConfigurationError("Unknown tariff. Choose G11, G12, G12w, G13 or manual")
		for key in ("charge_on_days_off", "fixed_winter_time"):
			if not isinstance(options.get(key, False), bool):
				raise ConfigurationError(f"Option {key} must be a boolean")
		prog5_entity=None
		if tariff == "G13" or (tariff == "manual" and str(options.get("prog5_time_entity") or "").strip()):
			prog5_entity=_entity(options, "prog5_time_entity", "select")
		capacity=tuple(_entity(options, f"prog{index}_capacity_entity", "number") for index in range(1, 7))
		charge=tuple(_entity(options, f"prog{index}_charge_entity", "select") for index in range(1, 7))
		entities=EntityMap(
			battery_soc=_entity(options, "battery_soc_entity", "sensor"),
			capacity=capacity,
			charge=charge,
			grid_charge=_entity(options, "grid_charge_entity", "switch"),
			prog5_time=prog5_entity,
		)
		controlled=(*entities.capacity, *entities.charge, entities.grid_charge, entities.prog5_time)
		if len(set(controlled)) != len(controlled):
			raise ConfigurationError("Controlled entity ids must be unique")
		try:
			timezone=ZoneInfo(str(options.get("timezone", "Europe/Warsaw")))
		except ZoneInfoNotFoundError as error:
			raise ConfigurationError("timezone must be a valid IANA timezone") from error
		summer_start=MonthDay.parse(options.get("summer_start", "04-01"))
		winter_start=MonthDay.parse(options.get("winter_start", "10-01"))
		if summer_start >= winter_start:
			raise ConfigurationError("summer_start must be before winter_start")
		schedule=_schedule(options, tariff)
		night_start=ClockTime.parse(schedule.get("night_start", "22:00"))
		winter_night_start=ClockTime.parse(schedule["winter_night_start"]) if tariff == "G13" else night_start
		night_end=ClockTime.parse(schedule.get("night_end", "06:55"))
		if min(night_start, winter_night_start) <= night_end:
			raise ConfigurationError("night window must cross midnight")
		summer_day_start=ClockTime.parse(schedule.get("summer_day_start", "16:10"))
		summer_day_end=ClockTime.parse(schedule.get("summer_day_end", "18:55"))
		summer_prog5=ClockTime.parse(schedule.get("summer_prog5_time", "19:00")) if prog5_entity else None
		winter_day_start=ClockTime.parse(schedule.get("winter_day_start", "13:10"))
		winter_day_end=ClockTime.parse(schedule.get("winter_day_end", "15:55"))
		winter_prog5=ClockTime.parse(schedule.get("winter_prog5_time", "16:00")) if prog5_entity else None
		for name,start,end,prog5,evening in (
			("summer", summer_day_start, summer_day_end, summer_prog5, night_start),
			("winter", winter_day_start, winter_day_end, winter_prog5, winter_night_start),
		):
			if not night_end <= start < end < evening:
				raise ConfigurationError(f"Invalid or overlapping {name} day and night windows")
			if prog5 is not None and end >= prog5:
				raise ConfigurationError(f"{name} day must end before Prog5 time")
		reset_capacity=_number(options, "reset_capacity", 20)
		if reset_capacity > 100:
			raise ConfigurationError("reset_capacity must not exceed 100")
		mqtt_base=str(options.get("mqtt_base_topic", "battery_charge_controller")).strip(" / ")
		discovery=str(options.get("mqtt_discovery_prefix", "homeassistant")).strip(" / ")
		if not mqtt_base or not discovery:
			raise ConfigurationError("MQTT topics cannot be empty")
		active=str(options.get("active_charge_option", "Allow Grid & Gen")).strip()
		reset=str(options.get("reset_charge_option", "Allow Gen")).strip()
		if not active or not reset:
			raise ConfigurationError("Charge select options cannot be empty")
		verify_timeout=_number(options, "verify_timeout_seconds", 30, 0.001)
		verify_poll=_number(options, "verify_poll_seconds", 2, 0.001)
		if verify_poll > verify_timeout:
			raise ConfigurationError("verify_poll_seconds must not exceed verify_timeout_seconds")
		return cls(
			tariff=tariff,
			charge_on_days_off=options.get("charge_on_days_off", False),
			fixed_winter_time=options.get("fixed_winter_time", False),
			forecast_condition_enabled=bool(options.get("forecast_condition_enabled", False)),
			forecast_entity=_entity(options, "forecast_entity", "sensor") if options.get("forecast_condition_enabled", False) else None,
			entities=entities,
			timezone=timezone,
			summer_start=summer_start,
			winter_start=winter_start,
			night_start=night_start,
			winter_night_start=winter_night_start,
			night_end=night_end,
			summer_day_start=summer_day_start,
			summer_day_end=summer_day_end,
			summer_prog5_time=summer_prog5,
			winter_day_start=winter_day_start,
			winter_day_end=winter_day_end,
			winter_prog5_time=winter_prog5,
			night=ChargeModel(
				_number(options, "night_full_charge_minutes", 157, 0.001),
				_number(options, "night_reference_soc_range", 80, 0.001),
				_number(options, "night_safety_minutes", 15),
			),
			day=ChargeModel(
				_number(options, "day_full_charge_minutes", 201, 0.001),
				_number(options, "day_reference_soc_range", 80, 0.001),
				_number(options, "day_safety_minutes", 0),
			),
			evaluation_seconds=_integer(options, "evaluation_seconds", 300, 1),
			soc_stale_seconds=_integer(options, "soc_stale_seconds", 180, 1),
			verify_delay_seconds=_number(options, "verify_delay_seconds", 2),
			verify_timeout_seconds=verify_timeout,
			verify_poll_seconds=verify_poll,
			verified_mismatch_retries=_integer(options, "verified_mismatch_retries", 2, 1),
			reset_capacity=reset_capacity,
			active_charge_option=active,
			reset_charge_option=reset,
			mqtt_base_topic=mqtt_base,
			mqtt_discovery_prefix=discovery,
			device_name=str(options.get("device_name", "Ładowanie baterii")).strip() or "Ładowanie baterii",
			log_level=str(options.get("log_level", "INFO")).upper(),
		)
