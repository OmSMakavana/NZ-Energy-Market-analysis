import pandas as pd
import numpy as np

df = pd.read_csv("data/filtered_BEN_OTA_2025.csv")
df = df[df["TradingPeriod"] <= 48]
df["TradingDate"] = pd.to_datetime(df["TradingDate"])
df["Month"] = df["TradingDate"].dt.month
df["DayOfWeek"] = df["TradingDate"].dt.day_name()
df["Hour"] = ((df["TradingPeriod"] - 1) // 2)
print(df[["TradingDate","Month","DayOfWeek","Hour","TradingPeriod"]].head())
hourly_avg = df.groupby(["Hour", "PointOfConnection"])["DollarsPerMegawattHour"].mean().reset_index()
print(hourly_avg)
hourly_avg.to_csv("data/hourly_avg.csv", index=False)

from sklearn.linear_model import LinearRegression
from sklearn.model_selection import train_test_split
from sklearn.metrics import mean_absolute_error

df["is_OTA"] = (df["PointOfConnection"] == "OTA2201").astype(int)

X = df[["Hour", "Month", "is_OTA"]]
y = df["DollarsPerMegawattHour"]

X_train, X_test, y_train, y_test = train_test_split(X, y, test_size=0.2, random_state=42)

model = LinearRegression()
model.fit(X_train, y_train)
predictions = model.predict(X_test)

mae = mean_absolute_error(y_test, predictions)
print("Mean Absolute Error (with node):", mae)

results_df = X_test.copy()
results_df["Actual"] = y_test
results_df["Predicted"] = predictions
results_df.to_csv("data/model_predictions.csv", index=False)