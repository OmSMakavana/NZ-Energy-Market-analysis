import pandas as pd
import sqlite3

df = pd.read_csv("data/filtered_BEN_OTA_2025.csv")

conn = sqlite3.connect("energy_market.db")

df.to_sql("prices", conn, if_exists="replace", index=False)

print("Done")
result = pd.read_sql("""SELECT TradingDatE, TradingPeriod, PointOfConnection, DollarsPerMegawattHour
                     FROM prices
                     ORDER BY DollarsPerMegawattHour DESC
                     LIMIT 10
                     """, conn)
print(result)
result.to_csv("data/top_spikes.csv", index=False)