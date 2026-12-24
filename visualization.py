
# %%
import pandas as pd
import numpy as np
import matplotlib.pyplot as plt

from matplotlib.patches import Circle, Rectangle
from matplotlib.animation import FuncAnimation
from IPython.display import HTML, display


# =====================================
# 1. 读取数据
# =====================================

DATA_PATH = (
    "data/"
    "offball_player_tracking_simulated_realistic_14400_rows.csv"
)

df = pd.read_csv(DATA_PATH)


# =====================================
# 2. 选择球员和比赛半场
# =====================================

PLAYER_ID = "P07"
HALF = 1

player = df[
    (df["player_id"] == PLAYER_ID) &
    (df["half"] == HALF)
].copy()

player = player.sort_values("elapsed_seconds")

# 删除无效坐标
player = player.dropna(
    subset=["position_x_m", "position_y_m"]
).reset_index(drop=True)

if player.empty:
    raise ValueError("没有找到有效的球员位置数据")


# =====================================
# 3. 创建足球场
# =====================================

fig, ax = plt.subplots(figsize=(12, 6))

ax.set_facecolor("#267A4B")

# 球场边界
ax.plot(
    [0, 40, 40, 0, 0],
    [0, 0, 20, 20, 0],
    color="white",
    linewidth=2
)

# 中线
ax.plot(
    [20, 20],
    [0, 20],
    color="white",
    linewidth=2
)

# 中圈
ax.add_patch(
    Circle(
        (20, 10),
        3,
        fill=False,
        color="white",
        linewidth=2
    )
)

# 禁区示意
ax.add_patch(
    Rectangle(
        (0, 4), 6, 12,
        fill=False,
        edgecolor="white",
        linewidth=2
    )
)

ax.add_patch(
    Rectangle(
        (34, 4), 6, 12,
        fill=False,
        edgecolor="white",
        linewidth=2
    )
)

ax.set_xlim(0, 40)
ax.set_ylim(0, 20)
ax.set_aspect("equal")

ax.set_xlabel("X Position (m)")
ax.set_ylabel("Y Position (m)")


# =====================================
# 4. 创建动态球员标记
# =====================================

# 球员当前位置
player_point, = ax.plot(
    [],
    [],
    marker="o",
    color="deepskyblue",
    markersize=12,
    markeredgecolor="white",
    markeredgewidth=2,
    linestyle="None"
)

# 球员已经走过的路线
trail_line, = ax.plot(
    [],
    [],
    color="yellow",
    linewidth=2,
    alpha=0.8
)

# 显示比赛时间
time_text = ax.text(
    0.02,
    0.95,
    "",
    transform=ax.transAxes,
    color="white",
    fontsize=12,
    fontweight="bold"
)

# 显示球员速度
speed_text = ax.text(
    0.02,
    0.88,
    "",
    transform=ax.transAxes,
    color="white",
    fontsize=11
)

# 显示累计距离
distance_text = ax.text(
    0.02,
    0.81,
    "",
    transform=ax.transAxes,
    color="white",
    fontsize=11
)


# =====================================
# 5. 定义动画更新函数
# =====================================

def update(frame):

    # 获取当前时间点的坐标
    current_x = player["position_x_m"].iloc[frame]
    current_y = player["position_y_m"].iloc[frame]

    # 更新球员位置
    player_point.set_data(
        [current_x],
        [current_y]
    )

    # 获取已经走过的路线
    trail_x = player["position_x_m"].iloc[:frame + 1]
    trail_y = player["position_y_m"].iloc[:frame + 1]

    trail_line.set_data(
        trail_x,
        trail_y
    )

    # 获取当前比赛时间
    elapsed = player["elapsed_seconds"].iloc[frame]

    minutes = int(elapsed // 60)
    seconds = int(elapsed % 60)

    # 获取当前速度
    speed = player["speed_kmh"].iloc[frame]

    # 获取累计距离
    distance = player["cumulative_distance_m"].iloc[frame]

    # 更新文字
    time_text.set_text(
        f"Half {HALF} | Time: {minutes:02d}:{seconds:02d}"
    )

    if pd.isna(speed):
        speed_text.set_text("Speed: N/A")
    else:
        speed_text.set_text(
            f"Speed: {speed:.2f} km/h"
        )

    distance_text.set_text(
        f"Distance: {distance:.1f} m"
    )

    return (
        player_point,
        trail_line,
        time_text,
        speed_text,
        distance_text
    )


# =====================================
# 6. 创建动画
# =====================================

ani = FuncAnimation(
    fig,
    update,
    frames=len(player),
    interval=200,
    repeat=False,
    blit=False
)

ax.set_title(
    f"OFFBALL - {PLAYER_ID} Dynamic Tracking"
)

fig.tight_layout()


# =====================================
# 7. 在 Jupyter 中显示动画
# =====================================

display(
    HTML(
        ani.to_jshtml()
    )
)

plt.close(fig)

# %%
