
import time
import re
from pathlib import Path

import streamlit as st
import pandas as pd
import numpy as np

from nba_api.stats.endpoints import (
    LeagueDashPlayerStats,
    LeagueDashPlayerShotLocations
)
from nba_api.stats.static import teams

# =====================================================
# SETTINGS
# =====================================================

TARGET_SEASON = "2026-27"
CACHE_TTL_SECONDS = 86400
API_TIMEOUT = 10
MAX_RETRIES = 2

DATA_DIR = Path(__file__).resolve().parent / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)

st.set_page_config(
    page_title="NBA Shooting Analytics",
    page_icon="🏀",
    layout="wide"
)

# =====================================================
# TEAM LOGOS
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


def fg_color(value):

    if pd.isna(value):
        return ""

    if value < 0.30:
        return "background-color: #ff4d4d; color: black"

    if value < 0.40:
        return "background-color: #ffe066; color: black"

    return "background-color: #69db7c; color: black"


def format_pct(value):

    if pd.isna(value):
        return "N/A"

    return f"{value:.1%}"


def normalize_column(column):

    if isinstance(column, tuple):

        column = "_".join(
            str(part)
            for part in column
            if pd.notna(part)
            and str(part).strip()
            and not str(part).startswith("Unnamed")
        )

    column = str(column).upper().strip()

    column = re.sub(r"[^A-Z0-9]+", "_", column)

    return column.strip("_")


# =====================================================
# API RETRIES
# =====================================================

def nba_call_with_retries(fn):

    last_error = None

    for attempt in range(MAX_RETRIES):

        try:

            result = fn()

            if result.empty:
                raise ValueError("NBA API returned no data.")

            return result

        except Exception as error:

            last_error = error

            if attempt < MAX_RETRIES - 1:
                time.sleep(1)

    raise last_error


# =====================================================
# BACKUP DATA SYSTEM
# =====================================================

def get_backup_path(dataset, season, season_type):

    safe_type = season_type.lower().replace(" ", "_")

    return DATA_DIR / (
        f"{dataset}_{season}_{safe_type}.csv"
    )


def load_with_backup(fetch_function, backup_path):

    try:

        df = nba_call_with_retries(fetch_function)

        updated_at = pd.Timestamp.now(
            tz="UTC"
        ).isoformat()

        try:
            df.to_csv(backup_path, index=False)
        except OSError:
            pass

        return df, "NBA API", updated_at

    except Exception as error:

        if backup_path.exists():

            df = pd.read_csv(backup_path)

            updated_at = pd.Timestamp(
                backup_path.stat().st_mtime,
                unit="s",
                tz="UTC"
            ).isoformat()

            return df, "Saved CSV backup", updated_at

        raise RuntimeError(
            "NBA.com did not respond and no saved "
            f"backup exists. Details: {error}"
        ) from error


# =====================================================
# LOAD MAIN PLAYER STATISTICS
# =====================================================

@st.cache_data(
    ttl=CACHE_TTL_SECONDS,
    show_spinner=False
)
def load_main_stats(season, season_type):

    backup_path = get_backup_path(
        "player_stats",
        season,
        season_type
    )

    def fetch():

        return LeagueDashPlayerStats(
            season=season,
            season_type_all_star=season_type,
            per_mode_detailed="PerGame",
            timeout=API_TIMEOUT
        ).get_data_frames()[0]

    stats, source, updated_at = load_with_backup(
        fetch,
        backup_path
    )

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

    for column in numeric_columns:

        if column in stats.columns:

            stats[column] = pd.to_numeric(
                stats[column],
                errors="coerce"
            )

    # Effective field goal percentage
    stats["EFG_PCT"] = (
        stats["FGM"] + 0.5 * stats["FG3M"]
    ) / stats["FGA"].replace(0, np.nan)

    # Estimated true shooting percentage
    stats["TS_PCT"] = stats["PTS"] / (
        2 * (
            stats["FGA"] +
            0.44 * stats["FTA"]
        )
    ).replace(0, np.nan)

    # Two-point shooting
    stats["FG2M"] = stats["FGM"] - stats["FG3M"]

    stats["FG2A"] = stats["FGA"] - stats["FG3A"]

    stats["FG2_PCT"] = (
        stats["FG2M"] /
        stats["FG2A"].replace(0, np.nan)
    )

    # Three-point attempt rate
    stats["THREE_POINT_RATE"] = (
        stats["FG3A"] /
        stats["FGA"].replace(0, np.nan)
    )

    # Free throw attempt rate
    stats["FREE_THROW_RATE"] = (
        stats["FTA"] /
        stats["FGA"].replace(0, np.nan)
    )

    return stats, source, updated_at


# =====================================================
# LOAD SHOOTING ZONE DATA
# =====================================================

@st.cache_data(
    ttl=CACHE_TTL_SECONDS,
    show_spinner=False
)
def load_shot_data(season, season_type):

    backup_path = get_backup_path(
        "shot_zones",
        season,
        season_type
    )

    def fetch():

        df = LeagueDashPlayerShotLocations(
            season=season,
            season_type_all_star=season_type,
            distance_range="By Zone",
            per_mode_detailed="PerGame",
            timeout=API_TIMEOUT
        ).get_data_frames()[0]

        df.columns = [
            normalize_column(column)
            for column in df.columns
        ]

        return df

    df, source, updated_at = load_with_backup(
        fetch,
        backup_path
    )

    df.columns = [
        normalize_column(column)
        for column in df.columns
    ]

    for column in df.columns:

        if column.endswith("PLAYER_ID"):

            df = df.rename(
                columns={column: "PLAYER_ID"}
            )

            break

    for column in df.columns:

        if (
            column.endswith("_FGM")
            or column.endswith("_FGA")
            or column.endswith("_FG_PCT")
            or column == "PLAYER_ID"
        ):

            df[column] = pd.to_numeric(
                df[column],
                errors="coerce"
            )

    return df, source, updated_at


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

        # Match normalized NBA API headers
        fgm_matches = [
            col for col in shot_row.index
            if col == fgm_col
            or col.endswith("_" + fgm_col)
        ]

        fga_matches = [
            col for col in shot_row.index
            if col == fga_col
            or col.endswith("_" + fga_col)
        ]

        if not fgm_matches or not fga_matches:
            continue

        fgm = shot_row[fgm_matches[0]]

        fga = shot_row[fga_matches[0]]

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
# CUSTOM DASHBOARD CSS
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
# SIDEBAR
# =====================================================

with st.sidebar:

    st.header("🏀 Dashboard Filters")

    seasons = [
        "2026-27",
        "2025-26",
        "2024-25",
        "2023-24",
        "2022-23",
        "2021-22",
        "2020-21",
        "2019-20",
        "2018-19",
        "2017-18",
        "2016-17",
        "2015-16"
    ]

    season = st.selectbox(
        "NBA Season",
        seasons,
        index=seasons.index(TARGET_SEASON)
    )

    season_type = st.selectbox(
        "Season Type",
        ["Regular Season", "Playoffs"]
    )

    min_games = st.slider(
        "Minimum Games Played",
        0,
        82,
        0
    )

    if st.button(
        "🔄 Refresh Data",
        use_container_width=True
    ):

        load_main_stats.clear()
        load_shot_data.clear()

        st.rerun()

    st.divider()

    st.caption("Data cache: 24 hours")

    st.caption("API timeout: 10 seconds")

    st.caption("Maximum API attempts: 2")


# =====================================================
# DASHBOARD HEADER
# =====================================================

st.title("🏀 NBA Shooting Analytics")

st.caption(
    f"{season} {season_type} | "
    "NBA.com | Per-game statistics"
)


# =====================================================
# LOAD PLAYER STATISTICS
# =====================================================

try:

    with st.spinner(
        "Retrieving NBA player statistics..."
    ):

        stats, source, updated_at = load_main_stats(
            season,
            season_type
        )

except Exception as error:

    st.error(
        "NBA.com is currently unavailable "
        "or did not return data."
    )

    st.warning(
        "The dashboard could not retrieve live "
        "statistics and has no saved backup "
        "for this season."
    )

    with st.expander("Technical error details"):

        st.code(str(error))

    st.info(
        "Try another season or refresh later. "
        "If this continues on Streamlit Cloud, "
        "upload locally downloaded NBA CSV files "
        "to the GitHub data folder."
    )

    st.stop()


if stats.empty:

    st.warning(
        "No player statistics are available "
        "for this season."
    )

    st.stop()


if source == "Saved CSV backup":

    st.warning(
        "NBA.com is unavailable. "
        "Displaying previously saved statistics."
    )

else:

    st.success("NBA player statistics loaded.")


st.caption(
    f"Source: {source} | "
    f"Data retrieved or saved: {updated_at}"
)


# =====================================================
# FILTER PLAYERS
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

        st.warning(
            "No players match your filters."
        )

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
    filtered_stats["PLAYER_NAME"] == selected_player
].iloc[0]


player_id = int(player["PLAYER_ID"])

team = player["TEAM_ABBREVIATION"]


# =====================================================
# PLAYER PROFILE
# =====================================================

col1, col2, col3 = st.columns([1, 3, 1])

with col1:

    st.image(
        get_headshot(player_id),
        width=200
    )

with col2:

    st.header(selected_player)

    st.subheader(team)

    st.write(
        f"Games Played: {int(player['GP'])}"
    )

    st.write(
        f"Minutes Per Game: {player['MIN']:.1f}"
    )

with col3:

    logo = get_team_logo(team)

    if logo:

        st.image(
            logo,
            width=120
        )


# =====================================================
# KEY PERFORMANCE METRICS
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

# Radio navigation prevents unnecessary API requests.
# Unlike traditional Streamlit tabs, only the selected
# section below is executed.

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

    styled_overview = overview.style.format({

        "Made": "{:.1f}",

        "Attempts": "{:.1f}",

        "Percentage": "{:.1%}"

    }, na_rep="")

    st.dataframe(
        styled_overview,
        use_container_width=True,
        hide_index=True
    )

    c1, c2 = st.columns(2)

    with c1:

        st.subheader("Shooting Efficiency (%)")

        efficiency_chart = overview.set_index(
            "Shot Type"
        )[["Percentage"]] * 100

        st.bar_chart(efficiency_chart)

    with c2:

        st.subheader("Shooting Volume")

        volume_chart = overview[
            overview["Shot Type"] != "Field Goals"
        ].set_index("Shot Type")[
            ["Made", "Attempts"]
        ]

        st.bar_chart(volume_chart)

    st.subheader("Advanced Shooting Metrics")

    a1, a2, a3, a4 = st.columns(4)

    a1.metric(
        "2PT%",
        format_pct(player["FG2_PCT"])
    )

    a2.metric(
        "3PT Attempt Rate",
        format_pct(player["THREE_POINT_RATE"])
    )

    a3.metric(
        "Free Throw Rate",
        format_pct(player["FREE_THROW_RATE"])
    )

    field_goal_points = (
        2 * player["FGM"] + player["FG3M"]
    )

    points_per_shot = safe_divide(
        field_goal_points,
        player["FGA"]
    )

    a4.metric(
        "Points Per Field Goal Attempt",
        (
            f"{points_per_shot:.2f}"
            if pd.notna(points_per_shot)
            else "N/A"
        )
    )

    st.download_button(
        "Download Player Statistics",
        data=overview.to_csv(index=False),
        file_name=(
            f"{selected_player.replace(' ', '_')}"
            f"_{season}_shooting.csv"
        ),
        mime="text/csv"
    )


# =====================================================
# SHOOTING ZONE BREAKDOWN
# =====================================================

elif page == "🎯 Zone Breakdown":

    st.subheader("Shooting by Court Zone")

    try:

        with st.spinner(
            "Retrieving shooting zone statistics..."
        ):

            shot_data, shot_source, shot_updated = (
                load_shot_data(
                    season,
                    season_type
                )
            )

        st.caption(
            f"Source: {shot_source} | "
            f"Data retrieved or saved: {shot_updated}"
        )

        if shot_source == "Saved CSV backup":

            st.warning(
                "Displaying saved shooting zone data."
            )

        if "PLAYER_ID" not in shot_data.columns:

            st.error(
                "Player ID column was not found."
            )

            with st.expander("Available API columns"):

                st.write(
                    shot_data.columns.tolist()
                )

        else:

            player_shots = shot_data[
                shot_data["PLAYER_ID"] == player_id
            ]

            if player_shots.empty:

                st.warning(
                    "No zone data available "
                    "for this player."
                )

            else:

                df_zone = create_zone_dataframe(
                    player_shots.iloc[0],
                    player
                )

                styled = df_zone.style

                if hasattr(styled, "map"):

                    styled = styled.map(
                        fg_color,
                        subset=["FG%"]
                    )

                else:

                    styled = styled.applymap(
                        fg_color,
                        subset=["FG%"]
                    )

                styled = styled.format({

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
                ].copy()

                if not zone_chart.empty:

                    c1, c2 = st.columns(2)

                    with c1:

                        st.subheader(
                            "Shot Distribution (%)"
                        )

                        st.bar_chart(
                            zone_chart.set_index(
                                "Zone"
                            )["Shot Share"] * 100
                        )

                    with c2:

                        st.subheader(
                            "Points Per Shot"
                        )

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
                        "NBA shooting zone columns "
                        "could not be matched."
                    )

                st.download_button(
                    "Download Zone Statistics",
                    data=df_zone.to_csv(index=False),
                    file_name=(
                        f"{selected_player.replace(' ', '_')}"
                        f"_{season}_zones.csv"
                    ),
                    mime="text/csv"
                )

                with st.expander(
                    "Debug NBA API Columns"
                ):

                    st.write(
                        shot_data.columns.tolist()
                    )

    except Exception as error:

        st.error(
            "Shooting zone data is currently "
            "unavailable."
        )

        st.info(
            "You can still use the Shooting Overview "
            "and League Leaderboard sections."
        )

        with st.expander(
            "Technical error details"
        ):

            st.code(str(error))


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

        "Three Pointers Made": "FG3M",

        "Field Goals Made": "FGM"

    }

    c1, c2, c3 = st.columns(3)

    with c1:

        sort_metric = st.selectbox(
            "Rank Players By",
            list(sort_options.keys())
        )

    with c2:

        minimum_attempts = st.slider(
            "Minimum Relevant Attempts Per Game",
            0.0,
            25.0,
            3.0,
            step=0.5
        )

    with c3:

        number_players = st.selectbox(
            "Number of Players",
            [10, 25, 50, 100, 200, 500],
            index=2
        )

    selected_metric = sort_options[sort_metric]

    attempt_column = {

        "FG3_PCT": "FG3A",

        "FG3M": "FG3A",

        "FG2_PCT": "FG2A",

        "FT_PCT": "FTA"

    }.get(selected_metric, "FGA")

    leaderboard = filtered_stats[
        filtered_stats[attempt_column]
        >= minimum_attempts
    ].copy()

    leaderboard = leaderboard.dropna(
        subset=[selected_metric]
    )

    leaderboard = leaderboard.sort_values(
        selected_metric,
        ascending=False
    ).head(number_players)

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
        file_name=(
            f"NBA_{season}_leaderboard.csv"
        ),
        mime="text/csv"
    )


# =====================================================
# FOOTER
# =====================================================

st.divider()

st.caption(
    "NBA Shooting Analytics | "
    "Data Source: NBA.com | "
    "Built with Python, Pandas and Streamlit"
)
