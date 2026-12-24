
import pandas as pd

# 读取 CSV 文件
df = pd.read_csv(
    "data/offball_football_tracking_demo_14400_rows.csv"
)
distance = df.groupby("player_id")["interval_distance_m"].sum()
print("每名球员的总跑动距离：")
print(distance)

top3 = distance.sort_values(ascending=False).head(3)

print("跑动距离前三名：")
print(top3)
