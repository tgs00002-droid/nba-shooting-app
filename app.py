
from pathlib import Path
import re

import streamlit as st
import pandas as pd
import numpy as np

from nba_api.stats.static import teams

# =====================================================
# SETTINGS
# =====================================================

TARGET_SEASON = "2026-27"

DATA_DIR = Path(__file__).resolve().parent / "data"

st.set_page_config(
    page_title="NBA Shooting Analytics",
    page_icon="🏀",
    layout="wide"
)

# =====================================================
# TEAM LOGOS AND HEADSHOTS
# =====================================================

TEAM_LOGOS = {
    team["abbreviation"]:
    f"https://cdn.nba.com/logos/nba/{team['id']}/primary/L/logo.svg"
    for team in teams.get_teams()
}


def get_team_logo(team):
    return TEAM_LOGOS.get(team, "")


def get_headshot(player_id):
    return (
        "https://cdn.nba.com/headshots/nba/latest/"
        f"260x190/{int(player_id)}.png"
    )


# =====================================================
# HELPER FUNCTIONS
# =====================================================

def safe_divide(a, b):

    if pd.isna(a) or pd.isna(b) or b <= 0:
        return np.nan

    return a / b


def format_pct(value):

    if pd.isna(value):
        return "N/A"

    return f"{value:.1%}"


def fg_color(value):

    if pd.isna(value):
        return ""

    if value < 0.30:
        return "background-color: #ff4d4d; color: black"

    if value < 0.40:
        return "background-color: #ffe066; color: black"

    return "background-color: #69db7c; color: black"


def normalize_column(column):

    column = str(column).upper().strip()

    return re.sub(
        r"[^A-Z0-9]+",
        "_",
        column
    ).strip("_")


def get_file_path(dataset, season, season_type):

    season_type = season_type.lower().replace(" ", "_")

    return DATA_DIR / (
        f"{dataset}_{season}_{season_type}.csv"
    )


# =====================================================
# FAST LOCAL CSV LOADING
# =====================================================

@st.cache_data(show_spinner=False)
def read_csv_file(file_path, modified_time):

    return pd.read_csv(file_path)


def load_csv(dataset, season, season_type):

    file_path = get_file_path(
        dataset,
        season,
        season_type
    )

    if not file_path.exists():
        return None

    return read_csv_file(
        str(file_path),
        file_path.stat().st_mtime
    )


# =====================================================
# LOAD PLAYER STATISTICS
# =====================================================

def load_main_stats(season, season_type):

    stats = load_csv(
        "player_stats",
        season,
        season_type
    )

    if stats is None:
        return None

    stats.columns = [
        normalize_column(c)
        for c in stats.columns
    ]

    numeric_columns = [
        "PLAYER_ID",
        "GP",
        "MIN",
        "PTS",
        "FGM",
        "FGA",
        "FG_PCT",
        "FG3M",
        "FG3A",
        "FG3_PCT",
        "FTM",
        "FTA",
        "FT_PCT"
    ]

    required = numeric_columns + [
        "PLAYER_NAME",
        "TEAM_ABBREVIATION"
    ]

    missing = [
        col for col in required
        if col not in stats.columns
    ]

    if missing:
        raise ValueError(
            f"Missing CSV columns: {missing}"
        )

    for col in numeric_columns:

        stats[col] = pd.to_numeric(
            stats[col],
            errors="coerce"
        )

    stats["FG2M"] = (
        stats["FGM"] - stats["FG3M"]
    )

    stats["FG2A"] = (
        stats["FGA"] - stats["FG3A"]
    )

    stats["FG2_PCT"] = (
        stats["FG2M"] /
        stats["FG2A"].replace(0, np.nan)
    )

    stats["EFG_PCT"] = (
        stats["FGM"] + 0.5 * stats["FG3M"]
    ) / stats["FGA"].replace(0, np.nan)

    stats["TS_PCT"] = stats["PTS"] / (
        2 * (
            stats["FGA"] +
            0.44 * stats["FTA"]
        )
    ).replace(0, np.nan)

    stats["THREE_POINT_RATE"] = (
        stats["FG3A"] /
        stats["FGA"].replace(0, np.nan)
    )

    stats["FREE_THROW_RATE"] = (
        stats["FTA"] /
        stats["FGA"].replace(0, np.nan)
    )

    return stats


# =====================================================
# LOAD SHOOTING ZONES
# =====================================================

def load_shot_data(season, season_type):

    df = load_csv(
        "shot_zones",
        season,
        season_type
    )

    if df is None:
        return None

    df.columns = [
        normalize_column(c)
        for c in df.columns
    ]

    for col in df.columns:

        if col.endswith("PLAYER_ID"):

            df = df.rename(
                columns={col: "PLAYER_ID"}
            )

            break

    for col in df.columns:

        if (
            col.endswith("_FGM")
            or col.endswith("_FGA")
            or col.endswith("_FG_PCT")
            or col == "PLAYER_ID"
        ):

            df[col] = pd.to_numeric(
                df[col],
                errors="coerce"
            )

    return df


# =====================================================
# CREATE SHOOTING ZONE DATAFRAME
# =====================================================

def create_zone_dataframe(shot_row, player):

    zones = [
        ("Restricted Area", "RESTRICTED_AREA", 2),
        (
            "In The Paint (Non-RA)",
            "IN_THE_PAINT_NON_RA",
            2
        ),
        ("Mid-Range", "MID_RANGE", 2),
        ("Left Corner 3", "LEFT_CORNER_3", 3),
        ("Right Corner 3", "RIGHT_CORNER_3", 3),
        (
            "Above the Break 3",
            "ABOVE_THE_BREAK_3",
            3
        ),
        ("Backcourt", "BACKCOURT", 3)
    ]

    records = []

    for zone_name, zone_key, shot_value in zones:

        fgm_col = f"{zone_key}_FGM"

        fga_col = f"{zone_key}_FGA"

        if fgm_col not in shot_row.index:
            continue

        if fga_col not in shot_row.index:
            continue

        fgm = shot_row[fgm_col]

        fga = shot_row[fga_col]

        points = fgm * shot_value

        records.append({

            "Zone": zone_name,

            "FGM": fgm,

            "FGA": fga,

            "FG%": safe_divide(fgm, fga),

            "PTS": points,

            "PTS/shot": safe_divide(
                points,
                fga
            ),

            "Shot Share": safe_divide(
                fga,
                player["FGA"]
            ),

            "FTM": np.nan,

            "FTA": np.nan,

            "FT%": np.nan

        })

    records.append({

        "Zone": "Free Throws",

        "FGM": np.nan,

        "FGA": np.nan,

        "FG%": np.nan,

        "PTS": player["FTM"],

        "PTS/shot": np.nan,

        "Shot Share": np.nan,

        "FTM": player["FTM"],

        "FTA": player["FTA"],

        "FT%": player["FT_PCT"]

    })

    return pd.DataFrame(records)


# =====================================================
# DASHBOARD DESIGN
# =====================================================

st.markdown(
    """
    <style>

    .block-container {
        padding-top: 2rem;
        padding-bottom: 2rem;
    }

    [data-testid="stMetric"] {
        border: 1px solid rgba(128,128,128,0.25);
        border-radius: 12px;
        padding: 15px;
    }

    [data-testid="stMetricValue"] {
        font-size: 28px;
        font-weight: 700;
    }

    </style>
    """,
    unsafe_allow_html=True
)


# =====================================================
# AVAILABLE SEASONS
# =====================================================

available_seasons = sorted({

    file.name.replace(
        "player_stats_", ""
    ).split("_")[0]

    for file in DATA_DIR.glob(
        "player_stats_*.csv"
    )

}, reverse=True)


# =====================================================
# SIDEBAR
# =====================================================

with st.sidebar:

    st.header("🏀 Dashboard Filters")

    season_options = available_seasons or [
        TARGET_SEASON
    ]

    season = st.selectbox(
        "NBA Season",
        season_options
    )

    available_types = [

        season_type

        for season_type in [
            "Regular Season",
            "Playoffs"
        ]

        if get_file_path(
            "player_stats",
            season,
            season_type
        ).exists()

    ]

    season_type = st.selectbox(
        "Season Type",
        available_types or ["Regular Season"]
    )

    min_games = st.slider(
        "Minimum Games Played",
        0,
        82,
        0
    )

    if st.button(
        "🔄 Reload Saved Data",
        use_container_width=True
    ):

        st.cache_data.clear()

        st.rerun()

    st.divider()

    st.caption("Data source: Saved NBA CSV files")

    st.caption("No live NBA API requests")


# =====================================================
# DASHBOARD HEADER
# =====================================================

st.title("🏀 NBA Shooting Analytics")

st.caption(
    f"{season} {season_type} | "
    "NBA.com statistics | Per-game averages"
)


# =====================================================
# LOAD DATA
# =====================================================

try:

    stats = load_main_stats(
        season,
        season_type
    )

except Exception as error:

    st.error(
        f"Unable to read player statistics: {error}"
    )

    st.stop()


if stats is None or stats.empty:

    st.warning(
        "No saved NBA statistics are available "
        "for this season yet."
    )

    st.info(
        "Run update_data.py and upload the generated "
        "data folder to GitHub."
    )

    st.code(
        "python update_data.py",
        language="bash"
    )

    st.stop()


st.success("NBA statistics loaded successfully.")


if "DATA_UPDATED_AT" in stats.columns:

    st.caption(
        "Last data collection: "
        f"{stats['DATA_UPDATED_AT'].iloc[0]}"
    )


# =====================================================
# TEAM AND PLAYER FILTERS
# =====================================================

filtered_stats = stats[
    stats["GP"] >= min_games
].copy()


with st.sidebar:

    team_options = ["All Teams"] + sorted(
        filtered_stats["TEAM_ABBREVIATION"]
        .dropna()
        .unique()
        .tolist()
    )

    selected_team = st.selectbox(
        "Select Team",
        team_options
    )

    if selected_team != "All Teams":

        filtered_stats = filtered_stats[
            filtered_stats["TEAM_ABBREVIATION"]
            == selected_team
        ].copy()

    player_options = sorted(
        filtered_stats["PLAYER_NAME"]
        .dropna()
        .unique()
        .tolist()
    )

    if not player_options:

        st.warning("No players match your filters.")

        st.stop()

    default_player = (
        player_options.index("LeBron James")
        if "LeBron James" in player_options
        else 0
    )

    selected_player = st.selectbox(
        "Select Player",
        player_options,
        index=default_player
    )


player = filtered_stats[
    filtered_stats["PLAYER_NAME"]
    == selected_player
].iloc[0]


player_id = int(player["PLAYER_ID"])

team = player["TEAM_ABBREVIATION"]


# =====================================================
# PLAYER PROFILE
# =====================================================

c1, c2, c3 = st.columns([1, 3, 1])

with c1:

    st.image(
        get_headshot(player_id),
        width=200
    )

with c2:

    st.header(selected_player)

    st.subheader(team)

    st.write(
        f"Games Played: {int(player['GP'])}"
    )

    st.write(
        f"Minutes Per Game: {player['MIN']:.1f}"
    )

with c3:

    logo = get_team_logo(team)

    if logo:
        st.image(logo, width=120)


# =====================================================
# PLAYER METRICS
# =====================================================

st.divider()

k1, k2, k3, k4, k5, k6 = st.columns(6)

k1.metric(
    "Points Per Game",
    f"{player['PTS']:.1f}"
)

k2.metric(
    "Field Goal %",
    format_pct(player["FG_PCT"])
)

k3.metric(
    "Three Point %",
    format_pct(player["FG3_PCT"])
)

k4.metric(
    "Free Throw %",
    format_pct(player["FT_PCT"])
)

k5.metric(
    "Effective FG%",
    format_pct(player["EFG_PCT"])
)

k6.metric(
    "True Shooting %",
    format_pct(player["TS_PCT"])
)


# =====================================================
# DASHBOARD NAVIGATION
# =====================================================

page = st.radio(
    "Dashboard Section",
    [
        "📊 Shooting Overview",
        "🎯 Zone Breakdown",
        "🏆 League Leaderboard"
    ],
    horizontal=True,
    label_visibility="collapsed"
)


# =====================================================
# SHOOTING OVERVIEW
# =====================================================

if page == "📊 Shooting Overview":

    st.subheader("Shooting Statistics")

    overview = pd.DataFrame({

        "Shot Type": [
            "Field Goals",
            "Two Pointers",
            "Three Pointers",
            "Free Throws"
        ],

        "Made": [
            player["FGM"],
            player["FG2M"],
            player["FG3M"],
            player["FTM"]
        ],

        "Attempts": [
            player["FGA"],
            player["FG2A"],
            player["FG3A"],
            player["FTA"]
        ],

        "Percentage": [
            player["FG_PCT"],
            player["FG2_PCT"],
            player["FG3_PCT"],
            player["FT_PCT"]
        ]

    })

    st.dataframe(
        overview.style.format({

            "Made": "{:.1f}",

            "Attempts": "{:.1f}",

            "Percentage": "{:.1%}"

        }, na_rep=""),

        use_container_width=True,

        hide_index=True
    )

    chart1, chart2 = st.columns(2)

    with chart1:

        st.subheader("Shooting Efficiency (%)")

        st.bar_chart(
            overview.set_index(
                "Shot Type"
            )["Percentage"] * 100
        )

    with chart2:

        st.subheader("Shooting Volume")

        st.bar_chart(
            overview[
                overview["Shot Type"] != "Field Goals"
            ].set_index(
                "Shot Type"
            )[["Made", "Attempts"]]
        )

    st.subheader("Advanced Shooting Metrics")

    a1, a2, a3, a4 = st.columns(4)

    a1.metric(
        "Two Point %",
        format_pct(player["FG2_PCT"])
    )

    a2.metric(
        "Three Point Attempt Rate",
        format_pct(player["THREE_POINT_RATE"])
    )

    a3.metric(
        "Free Throw Rate",
        format_pct(player["FREE_THROW_RATE"])
    )

    points_per_shot = safe_divide(
        2 * player["FGM"] + player["FG3M"],
        player["FGA"]
    )

    a4.metric(
        "Points Per Shot",
        (
            f"{points_per_shot:.2f}"
            if pd.notna(points_per_shot)
            else "N/A"
        )
    )

    st.download_button(
        "Download Player Statistics",
        data=overview.to_csv(index=False),
        file_name=f"{player_id}_{season}_shooting.csv",
        mime="text/csv"
    )


# =====================================================
# SHOOTING ZONE BREAKDOWN
# =====================================================

elif page == "🎯 Zone Breakdown":

    st.subheader("Shooting by Court Zone")

    shot_data = load_shot_data(
        season,
        season_type
    )

    if shot_data is None:

        st.warning(
            "Shooting zone data has not been "
            "downloaded for this season."
        )

    elif "PLAYER_ID" not in shot_data.columns:

        st.error(
            "PLAYER_ID is missing from the zone file."
        )

        st.write(shot_data.columns.tolist())

    else:

        player_shots = shot_data[
            shot_data["PLAYER_ID"] == player_id
        ]

        if player_shots.empty:

            st.warning(
                "No shooting zone data for this player."
            )

        else:

            df_zone = create_zone_dataframe(
                player_shots.iloc[0],
                player
            )

            styled = df_zone.style.map(
                fg_color,
                subset=["FG%"]
            ).format({

                "FGM": "{:.1f}",

                "FGA": "{:.1f}",

                "FG%": "{:.1%}",

                "PTS": "{:.1f}",

                "PTS/shot": "{:.2f}",

                "Shot Share": "{:.1%}",

                "FTM": "{:.1f}",

                "FTA": "{:.1f}",

                "FT%": "{:.1%}"

            }, na_rep="")

            st.dataframe(
                styled,
                use_container_width=True,
                hide_index=True
            )

            st.caption(
                "🔴 Below 30% | "
                "🟡 30–39.9% | "
                "🟢 40% and above"
            )

            zone_chart = df_zone[
                df_zone["Zone"] != "Free Throws"
            ]

            if not zone_chart.empty:

                z1, z2 = st.columns(2)

                with z1:

                    st.subheader(
                        "Shot Distribution (%)"
                    )

                    st.bar_chart(
                        zone_chart.set_index(
                            "Zone"
                        )["Shot Share"] * 100
                    )

                with z2:

                    st.subheader("Points Per Shot")

                    st.bar_chart(
                        zone_chart.set_index(
                            "Zone"
                        )["PTS/shot"]
                    )

                st.subheader(
                    "Field Goal Percentage by Zone"
                )

                st.bar_chart(
                    zone_chart.set_index(
                        "Zone"
                    )["FG%"] * 100
                )

            else:

                st.warning(
                    "No matching field goal zone columns."
                )

            st.download_button(
                "Download Zone Statistics",
                data=df_zone.to_csv(index=False),
                file_name=f"{player_id}_{season}_zones.csv",
                mime="text/csv"
            )


# =====================================================
# LEAGUE LEADERBOARD
# =====================================================

elif page == "🏆 League Leaderboard":

    st.subheader("NBA Shooting Leaderboard")

    sort_options = {

        "Points Per Game": "PTS",

        "Field Goal Percentage": "FG_PCT",

        "Two Point Percentage": "FG2_PCT",

        "Three Point Percentage": "FG3_PCT",

        "Free Throw Percentage": "FT_PCT",

        "Effective Field Goal Percentage": "EFG_PCT",

        "True Shooting Percentage": "TS_PCT",

        "Three Pointers Made": "FG3M"

    }

    l1, l2, l3 = st.columns(3)

    with l1:

        sort_metric = st.selectbox(
            "Rank Players By",
            list(sort_options.keys())
        )

    with l2:

        min_attempts = st.slider(
            "Minimum Relevant Attempts Per Game",
            0.0,
            25.0,
            3.0,
            step=0.5
        )

    with l3:

        top_n = st.selectbox(
            "Number of Players",
            [10, 25, 50, 100, 200, 500],
            index=2
        )

    metric = sort_options[sort_metric]

    attempt_column = {

        "FG3_PCT": "FG3A",

        "FG3M": "FG3A",

        "FG2_PCT": "FG2A",

        "FT_PCT": "FTA"

    }.get(metric, "FGA")

    leaderboard = filtered_stats[
        filtered_stats[attempt_column]
        >= min_attempts
    ].copy()

    leaderboard = leaderboard.dropna(
        subset=[metric]
    )

    leaderboard = leaderboard.sort_values(
        metric,
        ascending=False
    ).head(top_n)

    leaderboard = leaderboard[[

        "PLAYER_NAME",

        "TEAM_ABBREVIATION",

        "GP",

        "PTS",

        "FGM",

        "FGA",

        "FG_PCT",

        "FG2_PCT",

        "FG3M",

        "FG3A",

        "FG3_PCT",

        "FT_PCT",

        "EFG_PCT",

        "TS_PCT"

    ]].reset_index(drop=True)

    leaderboard.index += 1

    leaderboard.index.name = "Rank"

    leaderboard = leaderboard.rename(columns={

        "PLAYER_NAME": "Player",

        "TEAM_ABBREVIATION": "Team",

        "FG_PCT": "FG%",

        "FG2_PCT": "2PT%",

        "FG3_PCT": "3PT%",

        "FT_PCT": "FT%",

        "EFG_PCT": "eFG%",

        "TS_PCT": "TS%"

    })

    st.dataframe(
        leaderboard.style.format({

            "PTS": "{:.1f}",

            "FGM": "{:.1f}",

            "FGA": "{:.1f}",

            "FG3M": "{:.1f}",

            "FG3A": "{:.1f}",

            "FG%": "{:.1%}",

            "2PT%": "{:.1%}",

            "3PT%": "{:.1%}",

            "FT%": "{:.1%}",

            "eFG%": "{:.1%}",

            "TS%": "{:.1%}"

        }, na_rep=""),

        use_container_width=True,

        height=650
    )

    st.download_button(
        "Download NBA Leaderboard",
        data=leaderboard.to_csv(),
        file_name=f"NBA_{season}_leaderboard.csv",
        mime="text/csv"
    )


# =====================================================
# FOOTER
# =====================================================

st.divider()

st.caption(
    "NBA Shooting Analytics | "
    "Data Source: NBA.com saved statistics | "
    "Built with Python and Streamlit"
)
