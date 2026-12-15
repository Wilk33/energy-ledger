import unittest
from datetime import datetime, timedelta, timezone

from battery_charge_controller.calendar import Segment, window_for
from battery_charge_controller.config import AppConfig, ConfigurationError
from battery_charge_controller.runtime import BatteryChargeRuntime
from tests import test_charge_runtime as fixtures
from tests.test_charge_core import WARSAW, base_options


def profile(tariff, **options):
	return AppConfig.from_options({**base_options(), "tariff": tariff, **options})


def hours(window):
	return (window.start.strftime("%H:%M"), window.end.strftime("%H:%M"))


class TariffTests(unittest.TestCase):
	def test_upgrade_retains_custom_hours_and_prog5(self):
		config=AppConfig.from_options({**base_options(), "night_end": "05:41", "summer_day_start": "16:23"})
		self.assertEqual(config.tariff, "manual")
		self.assertFalse(config.charge_on_days_off)
		self.assertFalse(config.fixed_winter_time)
		self.assertEqual(str(config.night_end), "05:41")
		self.assertEqual(str(config.summer_day_start), "16:23")
		self.assertEqual(config.entities.prog5_time, base_options()["prog5_time_entity"])

	def test_g11_one_user_schedule_all_year(self):
		config=profile("G11", night_start="23:30", winter_day_end="17:00", summer_day_start="")
		for month in (1, 7):
			now=datetime(2026, month, 15, 13, tzinfo=WARSAW)
			self.assertEqual(hours(window_for(now, Segment.DAY, config)), ("13:10", "17:00"))
			self.assertEqual(hours(window_for(now, Segment.NIGHT, config)), ("23:30", "06:55"))

	def test_profiles_ignore_manual_fields_and_keep_five_minute_margin(self):
		for tariff,month,night,day in (
			("G12", 1, ("22:00", "05:55"), ("13:00", "14:55")),
			("G12w", 7, ("22:00", "05:55"), ("13:00", "14:55")),
			("G13", 3, ("21:00", "06:55"), ("13:00", "15:55")),
			("G13", 4, ("22:00", "06:55"), ("13:00", "18:55")),
			("G13", 9, ("22:00", "06:55"), ("13:00", "18:55")),
			("G13", 10, ("21:00", "06:55"), ("13:00", "15:55")),
		):
			with self.subTest(tariff=tariff, month=month):
				config=profile(tariff, night_start="", summer_prog5_time="bad", winter_day_end="22:30")
				now=datetime(2026, month, 1, 13, tzinfo=WARSAW)
				self.assertEqual(hours(window_for(now, Segment.DAY, config)), day)
				self.assertEqual(hours(window_for(now, Segment.NIGHT, config)), night)

	def test_g13_uses_evening_season_for_night_start_and_morning_soc_season(self):
		config=profile("G13")
		for month,day,start,season in ((3,31,"21:00","summer"), (9,30,"22:00","winter")):
			before=window_for(datetime(2026,month,day,22,tzinfo=WARSAW),Segment.NIGHT,config)
			after=window_for(datetime(2026,month+1,1,1,tzinfo=WARSAW),Segment.NIGHT,config)
			self.assertEqual(before, after)
			self.assertEqual(hours(before), (start, "06:55"))
			self.assertEqual(before.season.value, season)

	def test_fixed_meter_clock_on_dst_nights(self):
		config=profile("G12", fixed_winter_time=True)
		for month,day,start,end in ((3,29,"22:00","06:55"),(10,25,"23:00","05:55")):
			window=window_for(datetime(2026,month,day,2,30,tzinfo=WARSAW), Segment.NIGHT, config)
			self.assertEqual(hours(window), (start,end))
			self.assertEqual(window.end.astimezone(timezone.utc)-window.start.astimezone(timezone.utc),
				timedelta(hours=7,minutes=55))

	def test_soc_season_override_does_not_move_g13_peak(self):
		config=profile("G13",summer_start="05-01")
		window=window_for(datetime(2026,4,15,14,tzinfo=WARSAW),Segment.DAY,config)
		self.assertEqual(window.season.value,"winter")
		self.assertEqual(hours(window),("13:00","18:55"))

	def test_manual_without_prog5_and_invalid_configuration(self):
		self.assertIsNone(profile("manual", prog5_time_entity="", summer_prog5_time="").entities.prog5_time)
		for tariff,options in (("G13",{"prog5_time_entity":None}),("other",{}),
			("manual",{"night_end":"14:00"}),("G12",{"charge_on_days_off":"false"})):
			with self.subTest(tariff=tariff, options=options), self.assertRaises(ConfigurationError):
				profile(tariff, **options)


class TariffRuntimeTests(unittest.IsolatedAsyncioTestCase):
	async def asyncSetUp(self):
		await fixtures.ChargeRuntimeTests.asyncSetUp(self)

	async def asyncTearDown(self):
		self.temporary.cleanup()

	def setup_profile(self, tariff, **options):
		self.config=profile(tariff, **options)
		self.ha=fixtures.FakeHomeAssistant(self.config)
		self.ha.states[self.config.entities.battery_soc]="20"
		self.executor=fixtures.FakeExecutor(self.ha, self.config)
		self.runtime=BatteryChargeRuntime(self.config,self.ha,self.executor,self.mqtt,self.coordinator)

	async def test_no_time_entity_reads_or_writes(self):
		for tariff in ("G11","G12","G12w"):
			for value in ("",None,"select.old","bad"):
				self.setup_profile(tariff, prog5_time_entity=value)
				self.ha.missing.add(value)
				self.assertNotIn(value, self.runtime.watched_entities)
				self.assertNotIn(None, self.runtime.watched_entities)
				await self.runtime.initialize(datetime(2026,6,15,12,tzinfo=WARSAW))
				await self.runtime.evaluate(datetime(2026,10,1,14,tzinfo=WARSAW))
				self.assertEqual(self.executor.prog5_values, [])

	async def test_fixed_winter_prog5_follows_local_inverter_clock(self):
		self.setup_profile("G13", fixed_winter_time=True)
		for month,day in ((3,27),(3,30),(4,1),(10,1),(10,26)):
			await self.runtime.evaluate(datetime(2026,month,day,12,tzinfo=WARSAW))
		self.assertEqual(self.executor.prog5_values, ["16:00","17:00","20:00","17:00","16:00"])

	async def test_days_off_opt_in_preserves_windows_and_startup(self):
		for tariff in ("G12","G12w","G13"):
			for month,day in ((6,13),(6,14),(4,6),(12,24)):
				with self.subTest(tariff=tariff, month=month, day=day):
					self.setup_profile(tariff, charge_on_days_off=True)
					await self.runtime.evaluate(datetime(2026,month,day,11,tzinfo=WARSAW))
					self.assertEqual(self.executor.started, [])
					now=datetime(2026,month,day,5,50,tzinfo=WARSAW)
					await self.runtime.evaluate(now)
					self.assertEqual(self.executor.started, [(Segment.NIGHT,80)])
					self.ha.states[self.config.entities.capacity[0]]="80"
					self.ha.states[self.config.entities.charge[0]]=self.config.active_charge_option
					self.runtime.active_segment=None
					await self.runtime.initialize(now)
					self.assertEqual(self.runtime.active_segment, Segment.NIGHT)
					await self.runtime.evaluate(datetime(2026,month,day,7,tzinfo=WARSAW))
					await self.runtime.evaluate(datetime(2026,month,day,14,50,tzinfo=WARSAW))
					if tariff == "G13" and month in (4,6):
						self.assertEqual(self.executor.started, [(Segment.NIGHT,80)])
						await self.runtime.evaluate(datetime(2026,month,day,18,50,tzinfo=WARSAW))
					self.assertEqual(self.executor.started[-1], (Segment.DAY,80))
					self.coordinator.completed.clear()

	async def test_hard_stop_precedes_unavailable_soc(self):
		self.setup_profile("G12")
		await self.runtime.evaluate(datetime(2026,6,15,14,54,tzinfo=WARSAW))
		self.ha.states[self.config.entities.battery_soc]="unavailable"
		await self.runtime.evaluate(datetime(2026,6,15,14,55,tzinfo=WARSAW))
		self.assertEqual(self.executor.reset_reasons, ["hard_stop"])

	async def test_short_window_preserves_original_target_and_hard_stop(self):
		self.setup_profile("G12", day_full_charge_minutes=600)
		self.coordinator.apply_number("day_summer_target",100)
		now=datetime(2026,6,15,13,0,tzinfo=WARSAW)
		await self.runtime.evaluate(now)
		self.assertEqual(self.executor.started,[(Segment.DAY,100)])
		self.ha.states[self.config.entities.battery_soc]="37"
		await self.runtime.evaluate(now.replace(hour=14,minute=55))
		self.assertEqual(self.executor.reset_reasons,["hard_stop"])
		self.assertEqual(self.coordinator.settings.day_summer_target,100)

	async def test_timer_tracks_opening_and_calculated_start(self):
		self.setup_profile("G12w", evaluation_seconds=3600, day_full_charge_minutes=80)
		now=datetime(2026,6,15,12,59,50,tzinfo=WARSAW)
		self.assertEqual(self.runtime.next_delay(now),10)
		now=now.replace(hour=13,minute=54,second=50)
		await self.runtime.evaluate(now)
		self.assertEqual(self.executor.started,[])
		self.assertEqual(self.runtime.next_delay(now),10)
		await self.runtime.evaluate(now+timedelta(seconds=10))
		self.assertEqual(self.executor.started,[(Segment.DAY,80)])
		self.assertTrue(self.runtime.timer_changed.is_set())

	async def test_fixed_clock_lock_uses_local_midnight(self):
		self.setup_profile("G12", fixed_winter_time=True, night_full_charge_minutes=900)
		friday=datetime(2026,6,12,23,59,tzinfo=WARSAW)
		await self.runtime.evaluate(friday)
		self.assertEqual(self.executor.started,[(Segment.NIGHT,80)])
		await self.runtime.evaluate(friday+timedelta(minutes=1))
		self.assertEqual(self.executor.reset_reasons,["non_workday"])
