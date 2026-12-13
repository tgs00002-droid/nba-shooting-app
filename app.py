
import time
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

TARGET_SEASON = "2025-26"
CACHE_TTL_SECONDS = 300

st.set_page_config(
    page_title="NBA Shooting Analytics",
    page_icon="🏀",
    layout="wide"
)

# =====================================================
# TEAM LOGOS AND PLAYER HEADSHOTS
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


def fg_color(val):
    if pd.isna(val):
        return ""

    val = float(val)

    if val < 0.30:
        return "background-color: #ff4d4d; color: black"

    if val < 0.40:
        return "background-color: #ffe066; color: black"

    return "background-color: #69db7c; color: black"


def safe_divide(a, b):
    return a / b if pd.notna(b) and b > 0 else np.nan


# =====================================================
# NBA API RETRIES
# =====================================================

def nba_call_with_retries(fn, tries=3, base_sleep=2):
    last_error = None

    for attempt in range(tries):
        try:
            return fn()

        except Exception as e:
            last_error = e

            if attempt < tries - 1:
                time.sleep(base_sleep * (attempt + 1))

    raise last_error


# =====================================================
# LOAD PLAYER STATISTICS
# =====================================================

@st.cache_data(
    show_spinner=False,
    ttl=CACHE_TTL_SECONDS
)
def load_main_stats(season, season_type):

    def _call():
        return LeagueDashPlayerStats(
            season=season,
            season_type_all_star=season_type,
            per_mode_detailed="PerGame",
            timeout=60
        ).get_data_frames()[0]

    stats = nba_call_with_retries(_call)

    numeric_cols = [
        "PLAYER_ID", "GP", "MIN",
        "FGM", "FGA", "FG_PCT",
        "FG3M", "FG3A", "FG3_PCT",
        "FTM", "FTA", "FT_PCT",
        "PTS"
    ]

    for col in numeric_cols:
        if col in stats.columns:
            stats[col] = pd.to_numeric(
                stats[col],
                errors="coerce"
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

    return stats


# =====================================================
# LOAD SHOOTING ZONES
# =====================================================

@st.cache_data(
    show_spinner=False,
    ttl=CACHE_TTL_SECONDS
)
def load_shot_data(season, season_type):

    def _call():
        return LeagueDashPlayerShotLocations(
            season=season,
            season_type_all_star=season_type,
            distance_range="By Zone",
            per_mode_detailed="PerGame",
            timeout=60
        ).get_data_frames()[0]

    df = nba_call_with_retries(_call)

    # Flatten NBA API multi-level column headers
    def flatten_column(col):

        if isinstance(col, tuple):

            parts = [
                str(x).strip()
                for x in col
                if pd.notna(x)
                and str(x).strip()
                and not str(x).startswith("Unnamed")
            ]

            return "_".join(parts)

        return str(col).strip()

    df.columns = [
        flatten_column(col)
        for col in df.columns
    ]

    # Standardize column names
    df.columns = [
        col.upper()
        .replace(" ", "_")
        .replace("-", "_")
        for col in df.columns
    ]

    # Find PLAYER_ID even if NBA changes the header
    for col in df.columns:

        if col.endswith("PLAYER_ID"):
            df = df.rename(columns={col: "PLAYER_ID"})
            break

    for col in df.columns:

        if "FG" in col or col == "PLAYER_ID":
            df[col] = pd.to_numeric(
                df[col],
                errors="coerce"
            )

    return df


# =====================================================
# CREATE SHOOTING ZONE DATAFRAME
# =====================================================

def create_zone_dataframe(shot_row, player_stats):

    zones = [
        ("Restricted Area", "RESTRICTED_AREA", 2),
        ("In The Paint (Non-RA)", "IN_THE_PAINT_(NON_RA)", 2),
        ("Mid-Range", "MID_RANGE", 2),
        ("Left Corner 3", "LEFT_CORNER_3", 3),
        ("Right Corner 3", "RIGHT_CORNER_3", 3),
        ("Above the Break 3", "ABOVE_THE_BREAK_3", 3),
        ("Backcourt", "BACKCOURT", 3)
    ]

    records = []

    total_fga = player_stats["FGA"]

    for zone_name, zone_key, shot_value in zones:

        fgm_col = f"{zone_key}_FGM"
        fga_col = f"{zone_key}_FGA"

        # Skip zones not returned by the NBA API
        if fgm_col not in shot_row.index:
            continue

        if fga_col not in shot_row.index:
            continue

        fgm = shot_row[fgm_col]
        fga = shot_row[fga_col]

        fg_pct = safe_divide(fgm, fga)

        points = fgm * shot_value

        records.append({
            "Zone": zone_name,
            "FGM": fgm,
            "FGA": fga,
            "FG%": fg_pct,
            "PTS": points,
            "PTS/shot": safe_divide(points, fga),
            "Shot Share": safe_divide(fga, total_fga),
            "FTM": np.nan,
            "FTA": np.nan,
            "FT%": np.nan
        })

    # Add free throws separately
    records.append({
        "Zone": "Free Throws",
        "FGM": np.nan,
        "FGA": np.nan,
        "FG%": np.nan,
        "PTS": player_stats["FTM"],
        "PTS/shot": np.nan,
        "Shot Share": np.nan,
        "FTM": player_stats["FTM"],
        "FTA": player_stats["FTA"],
        "FT%": player_stats["FT_PCT"]
    })

    return pd.DataFrame(records)


# =====================================================
# SIDEBAR FILTERS
# =====================================================

with st.sidebar:

    st.header("🏀 Dashboard Filters")

    season = st.selectbox(
        "NBA Season",
        [
            "2026-27",
            "2025-26",
            "2024-25",
            "2023-24",
            "2022-23",
            "2021-22"
        ],
        index=1
    )

    season_type = st.selectbox(
        "Season Type",
        ["Regular Season", "Playoffs"]
    )

    min_games = st.slider(
        "Minimum Games Played",
        min_value=0,
        max_value=82,
        value=0
    )

    if st.button(
        "🔄 Refresh Data",
        use_container_width=True
    ):
        st.cache_data.clear()
        st.rerun()


# =====================================================
# LOAD DATA
# =====================================================

st.title("🏀 NBA Shooting Analytics")

st.caption(
    f"{season} {season_type} | Source: NBA.com | Per-game statistics"
)

try:

    with st.spinner("Loading NBA player statistics..."):

        stats = load_main_stats(
            season,
            season_type
        )

except Exception as e:

    st.error(
        "Unable to retrieve data from the NBA API."
    )

    st.code(str(e))

    st.stop()


if stats.empty:

    st.warning("No player statistics available.")

    st.stop()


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
        ]

    player_options = sorted(
        filtered_stats["PLAYER_NAME"]
        .dropna()
        .unique()
        .tolist()
    )

    if not player_options:

        st.warning("No players match your filters.")

        st.stop()

    selected_player = st.selectbox(
        "Select Player",
        player_options,
        index=(
            player_options.index("LeBron James")
            if "LeBron James" in player_options
            else 0
        )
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
        width=180
    )

with col2:

    st.header(selected_player)

    st.subheader(team)

    st.write(
        f"Games Played: {int(player['GP'])} | "
        f"Minutes: {player['MIN']:.1f}"
    )

with col3:

    logo = get_team_logo(team)

    if logo:
        st.image(logo, width=100)


# =====================================================
# KPI METRICS
# =====================================================

st.divider()

k1, k2, k3, k4, k5, k6 = st.columns(6)

k1.metric(
    "Points",
    f"{player['PTS']:.1f}"
)

k2.metric(
    "FG%",
    f"{player['FG_PCT']:.1%}"
)

k3.metric(
    "3PT%",
    f"{player['FG3_PCT']:.1%}"
)

k4.metric(
    "FT%",
    f"{player['FT_PCT']:.1%}"
)

k5.metric(
    "Effective FG%",
    f"{player['EFG_PCT']:.1%}"
)

k6.metric(
    "True Shooting%",
    f"{player['TS_PCT']:.1%}"
)


# =====================================================
# DASHBOARD TABS
# =====================================================

tab1, tab2, tab3 = st.tabs([
    "📊 Shooting Overview",
    "🎯 Zone Breakdown",
    "🏆 League Leaderboard"
])


# =====================================================
# TAB 1: SHOOTING OVERVIEW
# =====================================================

with tab1:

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
            player["FGM"] - player["FG3M"],
            player["FG3M"],
            player["FTM"]
        ],

        "Attempts": [
            player["FGA"],
            player["FGA"] - player["FG3A"],
            player["FG3A"],
            player["FTA"]
        ]
    })

    overview["Percentage"] = (
        overview["Made"] /
        overview["Attempts"].replace(0, np.nan)
    )

    st.dataframe(
        overview.style.format({
            "Made": "{:.1f}",
            "Attempts": "{:.1f}",
            "Percentage": "{:.1%}"
        }, na_rep=""),
        use_container_width=True,
        hide_index=True
    )

    st.subheader("Shooting Efficiency")

    chart_data = overview.set_index("Shot Type")[
        ["Percentage"]
    ] * 100

    st.bar_chart(chart_data)


# =====================================================
# TAB 2: SHOOTING ZONE BREAKDOWN
# =====================================================

with tab2:

    st.subheader("Shooting by Court Zone")

    try:

        with st.spinner("Loading shooting zone data..."):

            shot_data = load_shot_data(
                season,
                season_type
            )

        if "PLAYER_ID" not in shot_data.columns:

            st.error(
                "PLAYER_ID was not found in the shot data."
            )

            st.write(shot_data.columns.tolist())

        else:

            player_shots = shot_data[
                shot_data["PLAYER_ID"] == player_id
            ]

            if player_shots.empty:

                st.warning(
                    "No shooting zone data available "
                    "for this player."
                )

            else:

                # FIX: Define df_zone before styling it
                df_zone = create_zone_dataframe(
                    player_shots.iloc[0],
                    player
                )

                styled = df_zone.style

                # Support older and newer Pandas versions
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

                # Display dataframe only once
                st.dataframe(
                    styled,
                    use_container_width=True,
                    hide_index=True
                )

                zone_chart = df_zone[
                    df_zone["Zone"] != "Free Throws"
                ].copy()

                if not zone_chart.empty:

                    c1, c2 = st.columns(2)

                    with c1:

                        st.subheader("Shot Distribution (%)")

                        st.bar_chart(
                            zone_chart.set_index("Zone")[
                                "Shot Share"
                            ] * 100
                        )

                    with c2:

                        st.subheader("Points Per Shot")

                        st.bar_chart(
                            zone_chart.set_index("Zone")[
                                "PTS/shot"
                            ]
                        )

                st.caption(
                    "🔴 Below 30% | "
                    "🟡 30–39.9% | "
                    "🟢 40% and above"
                )

                if zone_chart.empty:

                    st.warning(
                        "Shooting zone headers could not "
                        "be matched."
                    )

                with st.expander("Debug: NBA API columns"):

                    st.write(shot_data.columns.tolist())

                st.download_button(
                    label="Download Shooting Zone Data",
                    data=df_zone.to_csv(index=False),
                    file_name=(
                        f"{selected_player.replace(' ', '_')}"
                        f"_{season}_shooting.csv"
                    ),
                    mime="text/csv"
                )

    except Exception as e:

        st.error("Unable to load shooting zone data.")

        st.code(str(e))


# =====================================================
# TAB 3: LEAGUE LEADERBOARD
# =====================================================

with tab3:

    st.subheader("NBA Shooting Leaderboard")

    sort_options = {

        "Points Per Game": "PTS",
        "Field Goal Percentage": "FG_PCT",
        "Three Point Percentage": "FG3_PCT",
        "Free Throw Percentage": "FT_PCT",
        "Effective Field Goal Percentage": "EFG_PCT",
        "True Shooting Percentage": "TS_PCT",
        "Three Pointers Made": "FG3M"
    }

    sort_metric = st.selectbox(
        "Rank Players By",
        list(sort_options.keys())
    )

    minimum_attempts = st.slider(
        "Minimum Field Goal Attempts Per Game",
        0.0,
        25.0,
        5.0,
        step=0.5
    )

    leaderboard = filtered_stats[
        filtered_stats["FGA"] >= minimum_attempts
    ].copy()

    leaderboard = leaderboard.sort_values(
        sort_options[sort_metric],
        ascending=False
    )

    leaderboard = leaderboard[[
        "PLAYER_NAME",
        "TEAM_ABBREVIATION",
        "GP",
        "PTS",
        "FGM",
        "FGA",
        "FG_PCT",
        "FG3M",
        "FG3A",
        "FG3_PCT",
        "FT_PCT",
        "EFG_PCT",
        "TS_PCT"
    ]].reset_index(drop=True)

    leaderboard.index += 1

    leaderboard = leaderboard.rename(columns={
        "PLAYER_NAME": "Player",
        "TEAM_ABBREVIATION": "Team",
        "FG_PCT": "FG%",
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
            "3PT%": "{:.1%}",
            "FT%": "{:.1%}",
            "eFG%": "{:.1%}",
            "TS%": "{:.1%}"

        }, na_rep=""),
        use_container_width=True,
        height=600
    )

    st.download_button(
        label="Download Leaderboard",
        data=leaderboard.to_csv(index=False),
        file_name=f"NBA_{season}_leaderboard.csv",
        mime="text/csv"
    )


# =====================================================
# FOOTER
# =====================================================

st.divider()

st.caption(
    "Data Source: NBA.com | "
    "Powered by NBA API and Streamlit | "
    "Cache refresh interval: 5 minutes"
)

