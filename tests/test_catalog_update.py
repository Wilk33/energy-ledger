import json
import tempfile
import unittest
from pathlib import Path
from datetime import date, datetime, timezone
from decimal import Decimal
from dataclasses import replace

from energy_ledger.catalog import CatalogError, load_catalog, select_tariff
from energy_ledger.ledger import EnergyLedger
from energy_ledger.runtime import BUILTIN_CATALOG, EnergyLedgerRuntime
from energy_ledger.tariff import WARSAW

from energy_ledger.catalog_update import install_catalog_bytes


VALID={
	"schema_version": 2,
	"tariffs": [{
		"id": "catalog-test",
		"provider": "TAURON Dystrybucja S.A.",
		"tariff": "G13",
		"valid_from": "2026-01-01",
		"valid_to": "2026-12-31",
		"prices": "net",
		"vat_rate": 0.23,
		"energy": {"morning_peak": 1, "afternoon_peak": 1, "other": 1},
		"distribution": {"morning_peak": 1, "afternoon_peak": 1, "other": 1},
		"quality": 1,
		"import_fees": {"oze": 1, "cogeneration": 1},
		"fixed_monthly": 1,
	}],
}


class CatalogUpdateTests(unittest.TestCase):
	def test_valid_download_replaces_catalog_atomically(self):
		with tempfile.TemporaryDirectory() as directory:
			target=Path(directory) / "catalog.json"
			target.write_text("old", encoding="utf-8")
			install_catalog_bytes(json.dumps(VALID).encode(), target)
			self.assertEqual(json.loads(target.read_text(encoding="utf-8"))["tariffs"][0]["id"], "catalog-test")

	def test_invalid_download_preserves_previous_catalog(self):
		with tempfile.TemporaryDirectory() as directory:
			target=Path(directory) / "catalog.json"
			target.write_text(json.dumps(VALID), encoding="utf-8")
			with self.assertRaises(ValueError):
				install_catalog_bytes(b"{}", target)
			self.assertEqual(json.loads(target.read_text(encoding="utf-8"))["tariffs"][0]["id"], "catalog-test")


	def test_future_only_download_preserves_working_catalog(self):
		with tempfile.TemporaryDirectory() as directory:
			target=Path(directory)/"catalog.json"
			target.write_bytes(b"previous")
			with self.assertRaises(CatalogError):
				install_catalog_bytes(json.dumps(VALID).encode(),target,date(2025,12,31))
			self.assertEqual(target.read_bytes(),b"previous")

	def test_warsaw_midnight_and_restart_close_december_at_old_rates(self):
		rt=EnergyLedgerRuntime(None,"",{"grid_import_total_entity":"sensor.i","grid_export_total_entity":"sensor.e","additional_fixed_monthly":0})
		rt.catalog=load_catalog(BUILTIN_CATALOG)
		january=select_tariff(rt.catalog,date(2027,1,1))
		rt.tariff_version=january.identifier
		rt.ledger=EnergyLedger(Decimal("0.8"),january.rates,now=datetime(2026,12,1,tzinfo=WARSAW))
		rt._advance(datetime(2026,12,31,22,59,tzinfo=timezone.utc))
		self.assertEqual(rt.ledger.rates.fixed_monthly,Decimal("10.86"))
		rt._advance(datetime(2026,12,31,23,tzinfo=timezone.utc))
		self.assertEqual(rt.ledger.state.current_period,"2027-01")
		self.assertEqual(rt.ledger.state.closed_periods[0].fixed_cost_pln,Decimal("13.36"))
		self.assertEqual(rt.ledger.rates,january.rates)
		self.assertEqual(rt.ledger.rates.import_fees["cogeneration"],Decimal("0.00341"))
		# A correction in the remote catalog can reuse the same tariff identifier.
		corrected=replace(january,rates=replace(january.rates,fixed_monthly=Decimal("21")))
		rt.catalog.insert(0,corrected)
		rt._advance(datetime(2027,1,2,tzinfo=WARSAW))
		self.assertEqual(rt.ledger.rates.fixed_monthly,Decimal("21"))
		self.assertEqual(rt.ledger.state.closed_periods[0].fixed_cost_pln,Decimal("13.36"))


if __name__ == "__main__":
	unittest.main()
