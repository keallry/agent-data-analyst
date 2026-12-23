"""Visualize football player movement trajectories on a futsal pitch.

The plotting function accepts an existing pandas DataFrame so it can be reused
by the FastAPI service and by local analysis scripts.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import matplotlib.pyplot as plt
import pandas as pd
from matplotlib.lines import Line2D
from matplotlib.patches import Circle, Rectangle

REQUIRED_COLUMNS = {
    "player_id",
    "team",
    "half",
    "elapsed_seconds",
    "jersey_number",
    "position_x_m",
    "position_y_m",
}

TEAM_COLORS = {
    "蓝队": "deepskyblue",
    "红队": "orangered",
}


def draw_pitch(ax: Any) -> None:
    """Draw a simplified 40 m x 20 m futsal pitch on an Axes."""
    ax.set_facecolor("seagreen")

    # Outer boundary and halfway line.
    ax.plot(
        [0, 40, 40, 0, 0],
        [0, 0, 20, 20, 0],
        color="white",
        linewidth=2,
    )
    ax.plot([20, 20], [0, 20], color="white", linewidth=2)

    # Centre circle and simplified rectangular penalty areas.
    ax.add_patch(
        Circle((20, 10), 3, fill=False, edgecolor="white", linewidth=2)
    )
    ax.add_patch(
        Rectangle((0, 4), 6, 12, fill=False, edgecolor="white", linewidth=2)
    )
    ax.add_patch(
        Rectangle((34, 4), 6, 12, fill=False, edgecolor="white", linewidth=2)
    )

    ax.set_xlim(0, 40)
    ax.set_ylim(0, 20)
    ax.set_aspect("equal", adjustable="box")
    ax.set_xlabel("X Position (m)")
    ax.set_ylabel("Y Position (m)")


def create_player_trajectory_chart(
    data: pd.DataFrame,
    half: int = 1,
    figsize: tuple[float, float] = (14, 8),
):
    """Return a Matplotlib Figure and Axes with player trajectories.

    Rows are grouped by player, sorted by elapsed time, and drawn in the
    corresponding team's color. The first and last positions are marked.
    """
    missing = REQUIRED_COLUMNS.difference(data.columns)
    if missing:
        missing_names = ", ".join(sorted(missing))
        raise ValueError(f"Missing required columns: {missing_names}")

    if half not in (1, 2):
        raise ValueError("half must be 1 or 2")

    match_data = data.loc[data["half"] == half].copy()
    if match_data.empty:
        raise ValueError(f"No records found for half {half}")

    match_data["position_x_m"] = pd.to_numeric(
        match_data["position_x_m"], errors="coerce"
    )
    match_data["position_y_m"] = pd.to_numeric(
        match_data["position_y_m"], errors="coerce"
    )
    match_data = match_data.dropna(
        subset=["player_id", "elapsed_seconds", "position_x_m", "position_y_m"]
    )

    if match_data.empty:
        raise ValueError(f"No valid position records found for half {half}")

    fig, ax = plt.subplots(figsize=figsize)
    draw_pitch(ax)

    for player_id, player_data in match_data.groupby("player_id"):
        player_data = player_data.sort_values("elapsed_seconds")
        team = str(player_data["team"].iloc[0])
        color = TEAM_COLORS.get(team, "gold")

        x = player_data["position_x_m"]
        y = player_data["position_y_m"]

        ax.plot(x, y, color=color, linewidth=1.2, alpha=0.75)

        ax.scatter(
            x.iloc[0],
            y.iloc[0],
            color=color,
            marker="o",
            s=35,
            edgecolors="white",
            zorder=4,
        )
        ax.scatter(
            x.iloc[-1],
            y.iloc[-1],
            color=color,
            marker="s",
            s=45,
            edgecolors="white",
            zorder=5,
        )

        jersey_number = player_data["jersey_number"].iloc[0]
        ax.annotate(
            str(jersey_number),
            (x.iloc[-1], y.iloc[-1]),
            xytext=(4, 4),
            textcoords="offset points",
            color="white",
            fontsize=8,
        )

    legend_items = [
        Line2D([0], [0], color=TEAM_COLORS["蓝队"], label="Blue Team"),
        Line2D([0], [0], color=TEAM_COLORS["红队"], label="Red Team"),
        Line2D(
            [0], [0], marker="o", color="white", markerfacecolor="gray",
            linestyle="None", label="Start",
        ),
        Line2D(
            [0], [0], marker="s", color="white", markerfacecolor="gray",
            linestyle="None", label="End",
        ),
    ]
    ax.legend(handles=legend_items, loc="upper right")
    ax.set_title(f"OFFBALL - Player Movement (Half {half})")
    fig.tight_layout()

    return fig, ax


def main() -> None:
    """Run the chart locally using the generated demo CSV."""
    csv_path = (
        Path(__file__).parent
        / "data"
        / "offball_football_tracking_demo_14400_rows.csv"
    )
    if not csv_path.exists():
        raise FileNotFoundError(
            f"Demo CSV not found at {csv_path}. "
            "Put the demo file in the project's data/ directory."
        )

    data = pd.read_csv(csv_path)
    fig, _ = create_player_trajectory_chart(data, half=1)
    plt.show()


if __name__ == "__main__":
    main()
