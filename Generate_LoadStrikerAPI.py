
import requests
import pandas as pd
import numpy as np
import time
import json
from pathlib import Path
from datetime import datetime, timezone
from dotenv import load_dotenv
import os





# ============================================================
# MAIN FUNCTION
# ============================================================

def full_last(seasons, api_key, base_url, base_dir, markets, save_every,
              request_delay, max_retries, resume, request_timeout):

    base_dir = Path(base_dir)
    base_dir.mkdir(parents=True, exist_ok=True)

    session = requests.Session()
    session.headers.update({"x-api-key": api_key})

    # --------------------------------------------------------
    # API FUNCTION
    # --------------------------------------------------------

    def fetch_api(endpoint, payload):

        for attempt in range(max_retries):

            try:
                response = session.post(
                    f"{base_url.rstrip('/')}/{endpoint}",
                    json=payload,
                    timeout=request_timeout
                )

                response.raise_for_status()
                result = response.json()

                data = result.get("data")

                if not isinstance(data, dict):
                    raise ValueError(
                        f"Unexpected API response: {result}"
                    )

                return data

            except (requests.RequestException, ValueError) as e:

                print(
                    f"API ERROR | {endpoint} | "
                    f"{payload} | Attempt {attempt + 1}: {e}"
                )

                if attempt < max_retries - 1:
                    time.sleep(2 ** (attempt + 1))

        return None

    # --------------------------------------------------------
    # CREATE DATAFRAMES
    # --------------------------------------------------------

    def create_props_df(records):

        df = pd.DataFrame(records)

        if df.empty:
            return df

        odds = pd.to_numeric(
            df.get("over_odds"),
            errors="coerce"
        )

        df["over_odds_decimal"] = np.where(
            odds > 0,
            1 + odds / 100,
            np.where(
                odds < 0,
                1 + 100 / odds.abs(),
                np.nan
            )
        )

        # Probability between 0 and 1
        df["implied_prob"] = (
            1 / df["over_odds_decimal"]
        )

        df = df.drop_duplicates()

        sort_cols = [
            col for col in
            ["game_id", "player_name", "market", "bookmaker"]
            if col in df.columns
        ]

        if sort_cols:
            df = df.sort_values(sort_cols)

        return df.reset_index(drop=True)

    def create_lineups_df(records):

        df = pd.DataFrame(records)

        if df.empty:
            return df

        df = df.drop_duplicates(
            subset=["game_id", "team_id", "player_id"]
        )

        df = df.sort_values(
            ["game_id", "team_id", "starter", "name"],
            ascending=[True, True, False, True]
        )

        return df.reset_index(drop=True)

    # --------------------------------------------------------
    # SAVE CHECKPOINT
    # --------------------------------------------------------

    def save_data(season_dir, props, lineups, progress):

        create_props_df(props).to_csv(
            season_dir / "player_props.csv",
            index=False,
            encoding="utf-8-sig"
        )

        create_lineups_df(lineups).to_csv(
            season_dir / "player_lineups.csv",
            index=False,
            encoding="utf-8-sig"
        )

        pd.DataFrame(
            progress,
            columns=["game_id", "status"]
        ).to_csv(
            season_dir / "fetch_progress.csv",
            index=False
        )

    # --------------------------------------------------------
    # LOAD EXISTING CSV
    # --------------------------------------------------------

    def load_records(path, dtype=None):

        if not resume or not path.exists():
            return []

        try:
            return pd.read_csv(
                path,
                dtype=dtype
            ).to_dict("records")

        except pd.errors.EmptyDataError:
            return []

    # --------------------------------------------------------
    # MAIN SEASON LOOP
    # --------------------------------------------------------

    summary = []

    try:

        for season in seasons:

            season_dir = base_dir / str(season)
            season_dir.mkdir(parents=True, exist_ok=True)

            print("\n" + "=" * 65)
            print(f"PROCESSING SEASON {season}")
            print("=" * 65)

            # =================================================
            # STEP 1: FETCH ALL GAMES
            # =================================================

            season_games = []
            offset = 0
            seen_offsets = set()
            games_fetch_success = True

            while True:

                data = fetch_api(
                    "list_games",
                    {
                        "season": season,
                        "offset": offset
                    }
                )

                if data is None:
                    games_fetch_success = False
                    break

                games = data.get("games", [])

                season_games.extend(games)

                print(
                    f"Season {season} | "
                    f"Offset {offset} | "
                    f"Fetched {len(games)} | "
                    f"Total {len(season_games)}"
                )

                next_offset = data.get("next_offset")

                if (
                    not games
                    or next_offset is None
                    or next_offset == offset
                    or next_offset in seen_offsets
                ):
                    break

                seen_offsets.add(offset)
                offset = next_offset

                time.sleep(request_delay)

            # =================================================
            # STEP 2: SAVE GAMES
            # =================================================

            games_path = season_dir / "games.csv"

            if games_fetch_success:

                df_games = pd.json_normalize(
                    season_games,
                    sep="_"
                )

                if not df_games.empty:

                    df_games = (
                        df_games
                        .drop_duplicates(subset=["game_id"])
                        .sort_values("date")
                        .reset_index(drop=True)
                    )

                    df_games.to_csv(
                        games_path,
                        index=False,
                        encoding="utf-8-sig"
                    )

                elif not games_path.exists():
                    print(f"No games found for {season}")
                    continue

            else:
                print(
                    f"Game fetch failed for {season}. "
                    "Using existing games.csv if available."
                )

            if not games_path.exists():
                print(f"Missing games.csv for {season}")
                continue

            # Always read the saved games file
            df_games = pd.read_csv(
                games_path,
                dtype={"game_id": str}
            )

            print(f"\nTotal games: {len(df_games)}")

            # =================================================
            # STEP 3: FILTER FINAL GAMES
            # =================================================

            df_final = df_games[
                df_games["status"].eq("final")
            ].copy()

            game_ids = (
                df_final["game_id"]
                .dropna()
                .drop_duplicates()
                .tolist()
            )

            print(f"Final games: {len(game_ids)}")

            # =================================================
            # STEP 4: LOAD EXISTING DATA
            # =================================================

            props_path = season_dir / "player_props.csv"
            lineups_path = season_dir / "player_lineups.csv"
            progress_path = season_dir / "fetch_progress.csv"

            all_props = load_records(
                props_path,
                dtype={
                    "game_id": str,
                    "player_id": str
                }
            )

            all_lineups = load_records(
                lineups_path,
                dtype={
                    "game_id": str,
                    "player_id": str,
                    "team_id": str
                }
            )

            progress = load_records(
                progress_path,
                dtype={"game_id": str}
            )

            completed_games = {
                row["game_id"]
                for row in progress
                if row.get("status") == "completed"
            }

            remaining_games = [
                game_id
                for game_id in game_ids
                if game_id not in completed_games
            ]

            print(f"Already completed: {len(completed_games)}")
            print(f"Remaining: {len(remaining_games)}")

            # =================================================
            # STEP 5: FETCH PROPS AND LINEUPS
            # =================================================

            for i, game_id in enumerate(
                remaining_games,
                start=1
            ):

                print(
                    f"\nSeason {season} | "
                    f"Game {i}/{len(remaining_games)} | "
                    f"ID {game_id}"
                )

                game_props = []
                game_lineups = []
                success = True

                # ---------------------------------------------
                # PLAYER PROPS
                # ---------------------------------------------

                for market in markets:

                    data = fetch_api(
                        "get_player_props",
                        {
                            "game_id": game_id,
                            "market": market
                        }
                    )

                    if data is None:
                        success = False
                        continue

                    props = data.get("props", [])

                    for prop in props:
                        game_props.append({
                            **prop,
                            "game_id": game_id
                        })

                    print(
                        f"  {market}: {len(props)} props"
                    )

                    time.sleep(request_delay)

                # ---------------------------------------------
                # LINEUPS
                # ---------------------------------------------

                data = fetch_api(
                    "get_lineups",
                    {"game_id": game_id}
                )

                if data is None:
                    success = False

                else:

                    lineups = data.get("lineups", [])

                    for team in lineups:

                        for group, is_starter in [
                            ("starting_xi", True),
                            ("substitutes", False)
                        ]:

                            for player in team.get(group, []):

                                game_lineups.append({
                                    **player,
                                    "game_id": game_id,
                                    "team_id": team.get("team_id"),
                                    "team_abbrev": team.get("abbrev"),
                                    "formation": team.get("formation"),
                                    "starter": is_starter
                                })

                    print(
                        f"  Lineups: {len(game_lineups)} players"
                    )

                time.sleep(request_delay)

                # ---------------------------------------------
                # UPDATE RESULTS
                # ---------------------------------------------

                if success:

                    all_props.extend(game_props)
                    all_lineups.extend(game_lineups)

                    progress = [
                        row for row in progress
                        if row["game_id"] != game_id
                    ]

                    progress.append({
                        "game_id": game_id,
                        "status": "completed"
                    })

                else:

                    print(
                        f"WARNING: Game {game_id} incomplete"
                    )

                    progress = [
                        row for row in progress
                        if row["game_id"] != game_id
                    ]

                    progress.append({
                        "game_id": game_id,
                        "status": "failed"
                    })

                # ---------------------------------------------
                # CHECKPOINT
                # ---------------------------------------------

                if i % save_every == 0:

                    save_data(
                        season_dir,
                        all_props,
                        all_lineups,
                        progress
                    )

                    print(
                        f"CHECKPOINT SAVED | Season {season}"
                    )

            # =================================================
            # STEP 6: FINAL SAVE
            # =================================================

            save_data(
                season_dir,
                all_props,
                all_lineups,
                progress
            )

            n_props = len(create_props_df(all_props))
            n_lineups = len(create_lineups_df(all_lineups))

            completed = sum(
                row["status"] == "completed"
                for row in progress
            )

            print("\n" + "-" * 50)
            print(f"SEASON {season} FINISHED")
            print(f"Games:        {len(df_games)}")
            print(f"Final games:  {len(game_ids)}")
            print(f"Completed:    {completed}")
            print(f"Player props: {n_props}")
            print(f"Lineups:      {n_lineups}")
            print("-" * 50)

            summary.append({
                "season": season,
                "games": len(df_games),
                "final_games": len(game_ids),
                "completed": completed,
                "player_props": n_props,
                "lineups": n_lineups
            })

    finally:
        session.close()

    # ========================================================
    # RETURN SUMMARY
    # ========================================================

    df_summary = pd.DataFrame(summary)

    print("\nALL SEASONS FINISHED")

    return df_summary



# ============================================================
# DELTA LOAD
# ============================================================

def delta_last(season, api_key, base_url, base_dir, markets, save_every,
               request_delay, max_retries, request_timeout):

    season_dir = Path(base_dir) / str(season)

    games_path = season_dir / "games.csv"
    props_path = season_dir / "player_props.csv"
    lineups_path = season_dir / "player_lineups.csv"
    progress_path = season_dir / "fetch_progress.csv"

    if not games_path.exists():
        raise FileNotFoundError(
            f"Missing games file: {games_path}"
        )

    session = requests.Session()
    session.headers.update({"x-api-key": api_key})

    def timestamp():
        return datetime.now(timezone.utc).isoformat()

    # --------------------------------------------------------
    # API
    # --------------------------------------------------------

    def fetch_api(endpoint, payload):

        for attempt in range(max_retries):
            try:
                response = session.post(
                    f"{base_url.rstrip('/')}/{endpoint}",
                    json=payload,
                    timeout=request_timeout
                )
                response.raise_for_status()

                data = response.json().get("data")

                if not isinstance(data, dict):
                    raise ValueError("Unexpected API response")

                return data

            except (requests.RequestException, ValueError) as e:
                print(
                    f"API ERROR | {endpoint} | "
                    f"Attempt {attempt + 1}: {e}"
                )

                if attempt < max_retries - 1:
                    time.sleep(2 ** (attempt + 1))

        return None

    # --------------------------------------------------------
    # CSV HELPERS
    # --------------------------------------------------------

    def read_csv(path, dtypes=None):

        if not path.exists():
            return pd.DataFrame()

        try:
            return pd.read_csv(path, dtype=dtypes)
        except pd.errors.EmptyDataError:
            return pd.DataFrame()

    def upsert(existing, incoming, keys):

        if incoming.empty:
            return existing.copy()

        if existing.empty:
            result = incoming.copy()
        else:
            # Preserve old columns and add new columns
            result = pd.concat(
                [existing, incoming],
                ignore_index=True
            )

        result = result.drop_duplicates(
            subset=keys,
            keep="last"
        ).reset_index(drop=True)

        return result

    def save_csv(df, path):
        df.to_csv(
            path,
            index=False,
            encoding="utf-8-sig"
        )

    # --------------------------------------------------------
    # STEP 1: READ CURRENT GAMES
    # --------------------------------------------------------

    try:

        df_games_old = read_csv(
            games_path,
            {"game_id": str}
        )

        if df_games_old.empty:
            raise ValueError("games.csv is empty")

        df_games_old["date"] = pd.to_datetime(
            df_games_old["date"],
            errors="coerce"
        )

        # Start at the earliest unfinished game so earlier results are refreshed.
        unfinished = df_games_old[
            df_games_old["status"].ne("final")
        ]

        # When a season is complete, refresh its last matchday.
        from_date = (unfinished["date"].min() if not unfinished.empty
                     else df_games_old["date"].max())

        if pd.isna(from_date):
            raise ValueError("No valid game date to start the delta load")

        from_date_str = from_date.strftime("%Y-%m-%d")

        print(f"\nDELTA LOAD | Season {season}")
        print(f"From date: {from_date_str}")

        old_ids = set(
            df_games_old["game_id"].dropna()
        )

        # ----------------------------------------------------
        # STEP 2: FETCH GAMES
        # ----------------------------------------------------

        all_new_games = []
        offset = 0
        seen_offsets = set()

        while True:

            data = fetch_api(
                "list_games",
                {
                    "season": season,
                    "from": from_date_str,
                    "offset": offset
                }
            )

            if data is None:
                raise RuntimeError(
                    "Game API failed. Existing files unchanged."
                )

            games = data.get("games", [])
            all_new_games.extend(games)

            print(
                f"Offset {offset} | "
                f"Fetched {len(games)} | "
                f"Total {len(all_new_games)}"
            )

            next_offset = data.get("next_offset")

            if (
                not games
                or next_offset is None
                or next_offset == offset
                or next_offset in seen_offsets
            ):
                break

            seen_offsets.add(offset)
            offset = next_offset

            time.sleep(request_delay)

        # ----------------------------------------------------
        # STEP 3: UPSERT GAMES
        # ----------------------------------------------------

        df_fetched = pd.json_normalize(
            all_new_games,
            sep="_"
        )

        if not df_fetched.empty:

            df_fetched["game_id"] = (
                df_fetched["game_id"].astype(str)
            )

            df_fetched["date"] = pd.to_datetime(
                df_fetched["date"],
                errors="coerce"
            )

            df_fetched["loaded_at"] = timestamp()

            df_fetched = df_fetched.drop_duplicates(
                subset=["game_id"],
                keep="last"
            )

        df_games = upsert(
            df_games_old,
            df_fetched,
            ["game_id"]
        )

        df_games = df_games.sort_values(
            "date"
        ).reset_index(drop=True)

        # Store dates consistently
        df_games["date"] = (
            df_games["date"].dt.strftime("%Y-%m-%d")
        )

        assert not df_games["game_id"].duplicated().any()

        save_csv(df_games, games_path)

        print(f"\nGames saved: {len(df_games)}")

        # ----------------------------------------------------
        # STEP 4: FIND GAMES NEEDING DETAIL FETCH
        # ----------------------------------------------------

        # Include previously failed or interrupted detail fetches as well as
        # newly final games. Successfully completed games remain untouched.
        candidate_ids = df_games.loc[
            df_games["status"].eq("final"), "game_id"
        ].dropna().drop_duplicates().tolist()

        # ----------------------------------------------------
        # STEP 5: READ EXISTING DETAIL FILES
        # ----------------------------------------------------

        df_props = read_csv(
            props_path,
            {"game_id": str, "player_id": str}
        )

        df_lineups = read_csv(
            lineups_path,
            {
                "game_id": str,
                "player_id": str,
                "team_id": str
            }
        )

        df_progress = read_csv(
            progress_path,
            {"game_id": str}
        )

        completed_ids = set()

        if not df_progress.empty:
            completed_ids = set(
                df_progress.loc[
                    df_progress["status"].eq("completed"),
                    "game_id"
                ]
            )

        game_ids = [
            game_id
            for game_id in candidate_ids
            if game_id not in completed_ids
        ]

        print(f"Final games: {len(candidate_ids)}")
        print(f"Detail API calls needed: {len(game_ids)}")

        # ----------------------------------------------------
        # STEP 6: FETCH PROPS + LINEUPS
        # ----------------------------------------------------

        for i, game_id in enumerate(game_ids, start=1):

            print(
                f"\n[{i}/{len(game_ids)}] Game {game_id}"
            )

            game_props = []
            game_lineups = []
            success = True

            # PLAYER PROPS
            for market in markets:

                data = fetch_api(
                    "get_player_props",
                    {
                        "game_id": game_id,
                        "market": market
                    }
                )

                if data is None:
                    success = False
                    continue

                for prop in data.get("props", []):
                    game_props.append({
                        **prop,
                        "game_id": game_id,
                        "loaded_at": timestamp()
                    })

                time.sleep(request_delay)

            # LINEUPS
            data = fetch_api(
                "get_lineups",
                {"game_id": game_id}
            )

            if data is None:
                success = False
            else:

                for team in data.get("lineups", []):

                    for group, starter in [
                        ("starting_xi", True),
                        ("substitutes", False)
                    ]:

                        for player in team.get(group, []):

                            game_lineups.append({
                                **player,
                                "game_id": game_id,
                                "team_id": team.get("team_id"),
                                "team_abbrev": team.get("abbrev"),
                                "formation": team.get("formation"),
                                "starter": starter,
                                "loaded_at": timestamp()
                            })

            # Only save complete games
            if success:

                # Replace all details for this game
                if not df_props.empty:
                    df_props = df_props[
                        df_props["game_id"] != game_id
                    ]

                if not df_lineups.empty:
                    df_lineups = df_lineups[
                        df_lineups["game_id"] != game_id
                    ]

                if game_props:
                    df_props = pd.concat(
                        [df_props, pd.DataFrame(game_props)],
                        ignore_index=True
                    )

                if game_lineups:
                    df_lineups = pd.concat(
                        [df_lineups, pd.DataFrame(game_lineups)],
                        ignore_index=True
                    )

                status = "completed"

            else:
                status = "failed"
                print(f"WARNING: Incomplete game {game_id}")

            # Update progress
            if not df_progress.empty:
                df_progress = df_progress[
                    df_progress["game_id"] != game_id
                ]

            df_progress = pd.concat(
                [
                    df_progress,
                    pd.DataFrame([{
                        "game_id": game_id,
                        "status": status,
                        "loaded_at": timestamp()
                    }])
                ],
                ignore_index=True
            )

            # Checkpoint
            if i % save_every == 0:
                save_csv(df_props, props_path)
                save_csv(df_lineups, lineups_path)
                save_csv(df_progress, progress_path)
                print("Checkpoint saved")

        # ----------------------------------------------------
        # STEP 7: CALCULATE ODDS
        # ----------------------------------------------------

        if not df_props.empty:

            odds = pd.to_numeric(
                df_props["over_odds"],
                errors="coerce"
            )

            df_props["over_odds_decimal"] = np.where(
                odds > 0,
                1 + odds / 100,
                np.where(
                    odds < 0,
                    1 + 100 / odds.abs(),
                    np.nan
                )
            )

            df_props["implied_prob"] = (
                1 / df_props["over_odds_decimal"]
            )

            # Remove exact duplicates
            df_props = df_props.drop_duplicates()

            df_props = df_props.sort_values(
                ["game_id", "player_name", "market"]
            ).reset_index(drop=True)

        if not df_lineups.empty:

            df_lineups = (
                df_lineups
                .drop_duplicates(
                    subset=["game_id", "team_id", "player_id"],
                    keep="last"
                )
                .sort_values(["game_id", "team_id", "name"])
                .reset_index(drop=True)
            )

        # ----------------------------------------------------
        # STEP 8: FINAL SAVE
        # ----------------------------------------------------

        save_csv(df_props, props_path)
        save_csv(df_lineups, lineups_path)
        save_csv(df_progress, progress_path)

        print("\n" + "=" * 55)
        print("DELTA LOAD FINISHED")
        print("=" * 55)

        print(f"Season:          {season}")
        print(f"From date:       {from_date_str}")
        print(f"Fetched games:   {len(df_fetched)}")
        print(f"New games:       {len(set(df_fetched['game_id']) - old_ids) if not df_fetched.empty else 0}")
        print(f"Detail games:    {len(game_ids)}")
        print(f"Total games:     {len(df_games)}")
        print(f"Total props:     {len(df_props)}")
        print(f"Total lineups:   {len(df_lineups)}")

        return {
            "games": df_games,
            "props": df_props,
            "lineups": df_lineups,
            "progress": df_progress
        }

    finally:
        session.close()


# ============================================================
# RUN
# ============================================================

def fetch_team_odds(season, api_key, base_url, base_dir, save_every,
                    request_delay, max_retries, request_timeout):
    """Hent closing odds for ferdige kamper som ikke allerede er lagret."""
    season_dir = Path(base_dir) / str(season)
    games_path = season_dir / "games.csv"
    output_path = season_dir / "team_odds.csv"
    games = pd.read_csv(games_path, dtype={"game_id": str})
    game_ids = games.loc[games["status"].eq("final"), "game_id"].dropna().drop_duplicates()

    if output_path.exists():
        try:
            existing = pd.read_csv(output_path, dtype={"game_id": str})
        except pd.errors.EmptyDataError:
            existing = pd.DataFrame()
    else:
        existing = pd.DataFrame()
    if not existing.empty:
        if "game_id" not in existing.columns:
            raise ValueError(f"Missing game_id in {output_path}")
        existing = existing.drop_duplicates(subset=["game_id"], keep="last")
    completed = set(existing["game_id"].dropna()) if "game_id" in existing else set()
    remaining = [game_id for game_id in game_ids if game_id not in completed]
    print(f"Team odds {season}: {len(completed)} saved, {len(remaining)} remaining")
    records = []

    def save():
        combined = pd.concat([existing, pd.DataFrame(records)], ignore_index=True)
        if not combined.empty:
            combined = combined.drop_duplicates(subset=["game_id"], keep="last")
            combined = combined.sort_values("game_id").reset_index(drop=True)
            combined.to_csv(output_path, index=False, encoding="utf-8-sig")
        return combined

    with requests.Session() as session:
        session.headers.update({"x-api-key": api_key})
        for index, game_id in enumerate(remaining, start=1):
            data = None
            for attempt in range(max_retries):
                try:
                    response = session.post(
                        f"{base_url.rstrip('/')}/get_game_probabilities",
                        json={"game_id": game_id, "snapshot_type": "closing"},
                        timeout=request_timeout,
                    )
                    response.raise_for_status()
                    result = response.json()
                    data = result.get("data", result)
                    if not isinstance(data, dict):
                        raise ValueError("Unexpected API response")
                    break
                except (requests.RequestException, ValueError) as error:
                    data = None
                    print(f"Team odds {game_id}: attempt {attempt + 1} failed: {error}")
                    if attempt < max_retries - 1:
                        time.sleep(2 ** (attempt + 1))

            if data and (data.get("moneyline") or data.get("totals") or data.get("spreads")):
                record = {"game_id": game_id, "home_team": data.get("home_team"),
                          "away_team": data.get("away_team"), "scheduled_start": data.get("scheduled_start"),
                          "snapshot_type": data.get("snapshot_type"), "count": data.get("count"),
                          "loaded_at": datetime.now(timezone.utc).isoformat()}
                moneyline = data.get("moneyline") or {}
                if moneyline:
                    record.update(pd.json_normalize(moneyline, sep="_").iloc[0].to_dict())
                record["spreads"] = json.dumps(data.get("spreads", []), ensure_ascii=False)
                record["totals"] = json.dumps(data.get("totals", []), ensure_ascii=False)
                records.append(record)
            else:
                print(f"Team odds {game_id}: no odds saved; will retry next run")
            if index % save_every == 0:
                save()
            time.sleep(request_delay)

    result = save()
    print(f"Team odds {season}: {len(records)} new, {len(result)} total")
    return result


def main(
    load_type="delta",
    api_key="YOUR_API_KEY",
    current_season=2026,
    seasons=(2026, 2025, 2024, 2023, 2022),
    base_url="https://mcp.strikerapi.com/v1",
    base_dir="Raw_Data_Striker_API",
    markets=("player_goal_scorer_anytime", "player_assists", "player_to_receive_card"),
    save_every=25,
    request_delay=0.2,
    max_retries=3,
    resume=True,
    request_timeout=30,
    include_team_odds=True,
    team_odds_request_delay=0.5,
):
    # Load environment variables
    load_dotenv()

    STRIKER_API_KEY = os.getenv("STRIKER_API_KEY")
    """Styr innstillingene her eller send dem inn ved kall til main()."""
    if load_type not in ("full", "delta"):
        raise ValueError("load_type must be 'full' or 'delta'")
    if save_every < 1 or max_retries < 1:
        raise ValueError("save_every and max_retries must be at least 1")
    if request_delay < 0 or team_odds_request_delay < 0 or request_timeout <= 0:
        raise ValueError("request delays must be nonnegative and request_timeout positive")

    config = dict(api_key=STRIKER_API_KEY, base_url=base_url, base_dir=base_dir,
                  markets=markets, save_every=save_every, request_delay=request_delay,
                  max_retries=max_retries, request_timeout=request_timeout)
    if load_type == "full":
        seasons = list(seasons)
        result = full_last(seasons=seasons, resume=resume, **config)
        odds_seasons = seasons
    else:
        result = delta_last(season=current_season, **config)
        odds_seasons = [current_season]
    if include_team_odds:
        for season in odds_seasons:
            if not (Path(base_dir) / str(season) / "games.csv").exists():
                print(f"Team odds {season}: games.csv missing, skipping")
                continue
            fetch_team_odds(season=season, api_key=STRIKER_API_KEY, base_url=base_url,
                            base_dir=base_dir, save_every=save_every,
                            request_delay=team_odds_request_delay, max_retries=max_retries,
                            request_timeout=request_timeout)
    return result


if __name__ == "__main__":
    result = main()
    print(result["games"].tail() if isinstance(result, dict) else result)
