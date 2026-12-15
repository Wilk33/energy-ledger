from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from enum import Enum

from .config import AppConfig, ClockTime


class Season(str, Enum):
	SUMMER="summer"
	WINTER="winter"


class Segment(str, Enum):
	NIGHT="night"
	DAY="day"


@dataclass(frozen=True)
class ChargeWindow:
	segment: Segment
	season: Season
	start: datetime
	end: datetime
	execution_key: str

	def contains(self, value: datetime) -> bool:
		utc=value.astimezone(timezone.utc)
		return self.start.astimezone(timezone.utc) <= utc < self.end.astimezone(timezone.utc)


def _easter_sunday(year: int) -> date:
	a=year%19
	b=year//100
	c=year%100
	d=b//4
	e=b%4
	f=(b+8)//25
	g=(b-f+1)//3
	h=(19*a+b-d-g+15)%30
	i=c//4
	k=c%4
	l=(32+2*e+2*i-h-k)%7
	m=(a+11*h+22*l)//451
	month=(h+l-7*m+114)//31
	day=((h+l-7*m+114)%31)+1
	return date(year, month, day)


def polish_public_holidays(year: int) -> set[date]:
	easter=_easter_sunday(year)
	result={
		date(year, 1, 1),
		date(year, 1, 6),
		easter,
		easter+timedelta(days=1),
		date(year, 5, 1),
		date(year, 5, 3),
		easter+timedelta(days=49),
		easter+timedelta(days=60),
		date(year, 8, 15),
		date(year, 11, 1),
		date(year, 11, 11),
		date(year, 12, 25),
		date(year, 12, 26),
	}
	if year >= 2025:
		result.add(date(year, 12, 24))
	return result


def is_workday(value: date) -> bool:
	return value.weekday() < 5 and value not in polish_public_holidays(value.year)


def charging_allowed(value: datetime, config: AppConfig) -> bool:
	# The user's weekend/holiday lock always follows local civil midnight.
	return config.charge_on_days_off or is_workday(value.astimezone(config.timezone).date())


def season_for(value: date, config: AppConfig) -> Season:
	marker=(value.month, value.day)
	start=(config.summer_start.month, config.summer_start.day)
	end=(config.winter_start.month, config.winter_start.day)
	return Season.SUMMER if start <= marker < end else Season.WINTER


def _summer_schedule(day: date, config: AppConfig) -> bool:
	# The operator's dates are independent of the user's seasonal SOC settings.
	if config.tariff == "G13":
		return 4 <= day.month <= 9
	return season_for(day, config) is Season.SUMMER


def _meter_zone(config: AppConfig):
	return timezone(timedelta(hours=1)) if config.fixed_winter_time else config.timezone


def _at(day: date, clock: ClockTime, config: AppConfig) -> datetime:
	return datetime.combine(day, time(clock.hour, clock.minute), _meter_zone(config)).astimezone(config.timezone)


def prog5_value(value: datetime, config: AppConfig) -> str | None:
	if config.entities.prog5_time is None:
		return None
	day=value.astimezone(config.timezone).date()
	clock=config.summer_prog5_time if _summer_schedule(day, config) else config.winter_prog5_time
	return _at(day, clock, config).strftime("%H:%M")


def window_for(value: datetime, segment: Segment, config: AppConfig) -> ChargeWindow:
	if value.tzinfo is None:
		raise ValueError("Timestamp must include a timezone")
	meter=value.astimezone(_meter_zone(config))
	day=meter.date()
	if segment is Segment.DAY:
		summer=_summer_schedule(day, config)
		start=_at(day, config.summer_day_start if summer else config.winter_day_start, config)
		end=_at(day, config.summer_day_end if summer else config.winter_day_end, config)
		return ChargeWindow(segment, season_for(day, config), start, end, f"day:{day.isoformat()}")
	if value.astimezone(timezone.utc) < _at(day, config.night_end, config).astimezone(timezone.utc):
		end_day=day
		start_day=end_day-timedelta(days=1)
	else:
		start_day=day
		end_day=start_day+timedelta(days=1)
	start=_at(start_day, config.night_start if _summer_schedule(start_day, config) else config.winter_night_start, config)
	end=_at(end_day, config.night_end, config)
	return ChargeWindow(segment, season_for(end_day, config), start, end, f"night:{end_day.isoformat()}")
