"""
Project-wide settings: nodes, period, data sources, paths and analysis thresholds.

Everything the analysis depends on is defined here, so a reviewer can see
every assumption in one place.
"""

from __future__ import annotations

from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]

# --- Scope -------------------------------------------------------------------

YEAR = 2025
NZ_TZ = "Pacific/Auckland"

#: Grid nodes analysed: a South Island hydro hub against Auckland's main demand node.
NODES = {
    "BEN2201": "Benmore (South Island hydro hub)",
    "OTA2201": "Otahuhu (Auckland demand centre)",
}
NODE_SHORT = {"BEN2201": "Benmore", "OTA2201": "Otahuhu"}
#: Substation locations (WGS84), converted from the NZTM coordinates in the
#: Electricity Authority's Network Supply Points table (BENMORE, OTAHUHU).
NODE_LOCATION = {"BEN2201": (-44.5656, 170.1936), "OTA2201": (-36.9547, 174.8625)}
NODE_ISLAND = {"BEN2201": "South Island", "OTA2201": "North Island"}

# --- Data sources (Electricity Authority, Electricity Market Information) -------

EMI = "https://www.emi.ea.govt.nz/Wholesale/Datasets"
PRICES_MONTHLY_URL = EMI + "/DispatchAndPricing/FinalEnergyPrices/ByMonth/{yyyymm}_FinalEnergyPrices.csv"
#: The monthly file for the latest month can stay "incomplete" on the EMI site;
#: the missing days are then taken from the daily files.
PRICES_MONTHLY_INCOMPLETE_URL = EMI + "/DispatchAndPricing/FinalEnergyPrices/ByMonth/{yyyymm}_FinalEnergyPrices_incomplete.csv"
PRICES_DAILY_URL = EMI + "/DispatchAndPricing/FinalEnergyPrices/{yyyymmdd}_FinalEnergyPrices.csv"
GENERATION_MONTHLY_URL = EMI + "/Generation/Generation_MD/{yyyymm}_Generation_MD.csv"

# --- Paths -----------------------------------------------------------------------

DATA_DIR = PROJECT_ROOT / "data"
RAW_DIR = DATA_DIR / "raw"  # downloaded source files (not committed)
RAW_PRICES_DIR = RAW_DIR / "prices"
RAW_GENERATION_DIR = RAW_DIR / "generation"
PROCESSED_DIR = DATA_DIR / "processed"  # cleaned datasets (committed, small)
OUTPUTS_DIR = DATA_DIR / "outputs"  # analysis results (committed, small)
DB_PATH = DATA_DIR / "energy_market.db"  # rebuilt by the pipeline (not committed)
POWERBI_DIR = PROJECT_ROOT / "powerbi"

# --- Analysis settings -----------------------------------------------------------

#: A trading period is a price spike when the price is at or above this level ($/MWh).
SPIKE_THRESHOLD = 500.0
#: Other thresholds reported alongside, to show how sensitive the spike counts are.
SPIKE_SENSITIVITY = (300.0, 500.0, 1000.0)

#: Battery used for the arbitrage estimate: 1 MW power, 2 MWh energy (2-hour battery).
BATTERY_POWER_MW = 1.0
BATTERY_ENERGY_MWH = 2.0
#: Round-trip efficiency: share of the energy bought that can be sold back.
BATTERY_ROUND_TRIP_EFFICIENCY = 0.85

#: Load-shifting example: a business moving this much daily consumption (MWh)
#: out of the most expensive hours into the cheapest ones.
LOAD_SHIFT_MWH_PER_DAY = 1.0
