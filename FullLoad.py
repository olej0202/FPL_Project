from pathlib import Path
from tempfile import NamedTemporaryFile

import pandas as pd
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from GenerateConfig import normalize_player_name


API = "https://fantasy.premierleague.com/api/"
MATCH_KEY = ["element", "fixture"]


def _get_json(session, endpoint):
    response = session.get(API + endpoint + "/", timeout=(10, 30))
    response.raise_for_status()
    return response.json()


def _replace_csv(frame, target):
    """Publish a complete file on the same volume, even if the download took minutes."""
    target.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=target.parent, prefix=target.stem, suffix=".tmp",
                            delete=False) as temp:
        path = Path(temp.name)
    try:
        frame.to_csv(path)
        path.replace(target)
    finally:
        path.unlink(missing_ok=True)


def _season_history(session, bootstrap, schedule):
    players = pd.DataFrame(bootstrap["elements"]).set_index("id", verify_integrity=True)
    teams = pd.DataFrame(bootstrap["teams"]).set_index("id", verify_integrity=True)
    positions = {p["id"]: p["singular_name_short"] for p in bootstrap["element_types"]}
    games = schedule.set_index("id", verify_integrity=True)
    rows = []
    for number, player_id in enumerate(players.index, start=1):
        history = _get_json(session, f"element-summary/{player_id}")["history"]
        if not isinstance(history, list) or any(row["element"] != player_id for row in history):
            raise ValueError(f"Invalid history for player {player_id}")
        if not history and players.at[player_id, "minutes"] > 0:
            raise ValueError(f"Missing history for player {player_id} with minutes")
        rows.extend(history)
        if number % 50 == 0 or number == len(players):
            print(f"FPL history: {number}/{len(players)} players", flush=True)

    if not rows:
        raise ValueError("Empty FPL season history, keeping the existing file")
    data = pd.DataFrame(rows)
    if data[MATCH_KEY].isna().any().any() or data.duplicated(MATCH_KEY).any():
        raise ValueError("Duplicate player/fixture in FPL history")
    missing = games.index[games.finished].difference(data.fixture)
    if len(missing):
        raise ValueError(f"Missing completed fixtures: {missing.tolist()}")

    # Keep the CSV schema used by GenerateDataset5. The bootstrap team is the
    # current club, which may be wrong for matches before a transfer.
    own = data.fixture.map(games.team_h).where(data.was_home, data.fixture.map(games.team_a))
    data["id_x"] = data.element
    data["second_name"] = data.element.map(players.second_name)
    data["team"] = own.map(teams.name)
    data["first_name"] = data.element.map(players.first_name)
    data["code_x"] = data.element.map(players.code)
    data["news"] = data.element.map(players.news)
    data["element_type"] = data.element.map(players.element_type)
    data["team_code"] = own.map(teams.code)
    data["Full_Name"] = data.first_name + "_" + data.second_name
    data["opponent_code"] = data.opponent_team.map(teams.code)
    data["opponent_name"] = data.opponent_team.map(teams.name)
    data["team_code2"] = data.team_code
    data["team_name"] = data.team
    data["position"] = data.element_type.map(positions)
    data["team_id"] = own
    required = ["team_code", "opponent_code", "position", "round", "minutes",
                "influence", "creativity", "threat", "ict_index"]
    if data[required].isna().any().any():
        raise ValueError("Incomplete FPL history or unknown fixture, team or position")
    return data.sort_values(["round", "fixture", "element"], ignore_index=True)


def _download_season(season):
    with requests.Session() as session:
        retry = Retry(total=3, backoff_factor=1, status_forcelist=(429, 500, 502, 503, 504))
        session.mount("https://", HTTPAdapter(max_retries=retry))
        bootstrap = _get_json(session, "bootstrap-static")
        schedule = pd.DataFrame(_get_json(session, "fixtures"))
        first = pd.to_datetime(schedule.kickoff_time, utc=True).min()
        if first.year != int(f"20{season}"):
            raise ValueError(f"FPL season starts in {first.year}, expected 20{season}")
        data = _season_history(session, bootstrap, schedule)

    threat = pd.to_numeric(data.threat).groupby(data["round"]).sum()
    if threat.eq(0).any():
        print("FPL rounds with zero Threat:", threat.index[threat.eq(0)].tolist())
    return data, schedule


def _merge_history(previous, fresh):
    """Replace every returned player/fixture and keep rows absent from this response."""
    # Fixture IDs distinguish double gameweeks and also survive GW rescheduling.
    old = previous.set_index(MATCH_KEY, verify_integrity=True)
    new = fresh.set_index(MATCH_KEY, verify_integrity=True)
    missing = old.loc[~old.index.isin(new.index)]
    added = (~new.index.isin(old.index)).sum()
    if not missing.empty:
        new = pd.concat([new, missing])
    result = new.reset_index().sort_values(["round", "fixture", "element"], ignore_index=True)
    print(f"FPL history: {added} added, {len(fresh) - added} refreshed, {len(missing)} retained")
    return result, missing.reset_index()


def _history_path(season):
    return Path(f"Raw_Data_{season}/Fantasy_season_20{season}_data.csv")


def _save_fixtures(season, schedule):
    schedule["event"] = schedule["event"].fillna(38).astype(int)
    _replace_csv(schedule, Path(f"Raw_Data_{season}/Fantasy_season_20{season}_Fixtures.csv"))


def fixtures(season):
    with requests.Session() as session:
        _save_fixtures(season, pd.DataFrame(_get_json(session, "fixtures")))


def Fulload(season):
    data, schedule = _download_season(season)
    _replace_csv(data, _history_path(season))
    _save_fixtures(season, schedule)


def Incremental(Has_been_error, season):
    """Refresh every player independently. Has_been_error is kept for older callers."""
    target = _history_path(season)
    fresh, _ = _download_season(season)
    previous = pd.read_csv(target, index_col=0) if target.exists() else fresh.iloc[:0]
    result, missing = _merge_history(previous, fresh)
    _replace_csv(result, target)
    errors = missing["Full_Name"].drop_duplicates().reset_index(drop=True).rename(0)
    _replace_csv(errors, target.with_name("Errors.csv"))


def current_players(season):
    # Fetch data from the FPL API
    url = "https://fantasy.premierleague.com/api/bootstrap-static/"
    response = requests.get(url)
    data = response.json()

    # Extract teams and players
    teams = data["teams"]
    players = data["elements"]

    team_mapping = {team["id"]: team["name"] for team in teams}
    players=pd.DataFrame(players)
    players_new=players[["code","element_type","cost_change_event","cost_change_event_fall","price_change_percent","cost_change_start_fall","cost_change_start","transfers_in","transfers_in_event","transfers_out","transfers_out_event","scout_risks","scout_news_link", "photo","team_code","team","opta_code","now_cost","selected_by_percent","expected_goals","web_name","news","defensive_contribution_per_90","opta_code", "minutes","clearances_blocks_interceptions","recoveries","tackles","defensive_contribution","id","first_name","second_name"]]

    players_new["name"]=players["first_name"]+" "+players["second_name"]
    players_new["name"]=players_new["name"].str.replace(" ", "_", n=1)
    players_new["chance_of_playing_this_round"]=players["chance_of_playing_this_round"]    
    players_new["name"] = players_new["name"].apply(normalize_player_name)

    players_new.to_csv(f"Raw_Data_{season}/current_players.csv")
    fixtures(season)
def current_teams(season):
    url = "https://fantasy.premierleague.com/api/bootstrap-static/"
    response = requests.get(url)
    data = response.json()
    

    # Extract teams and players
    teams = data["teams"]
    df_teams=pd.DataFrame(teams)
    df_teams.to_csv(f"Raw_Data_{season}/current_teams.csv")

def main_Extract(season, is_new_season=0, Has_been_error=0):
    if is_new_season == 1 or not _history_path(season).exists():
        Fulload(season)
    else:
        Incremental(Has_been_error, season)
    current_players(season)


if __name__ == "__main__":
    main_Extract(26)
