import pandas as pd
import glob

nodes = ["BEN2201", "OTA2201"]

all_files = glob.glob("data/2025*.csv")

dataframes = []

for file in all_files:
    df = pd.read_csv(file)
    filtered = df[df["PointOfConnection"].isin(nodes)]
    dataframes.append(filtered)

combined = pd.concat(dataframes)
print(combined.shape)
combined.to_csv("data/filtered_BEN_OTA_2025.csv", index=False)