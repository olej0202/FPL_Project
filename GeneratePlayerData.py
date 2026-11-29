import pandas as pd
import joblib
import numpy as np
from datetime import datetime

from GenerateConfig import Manual_Player_Risk,Manual_team_offensive_adjustments, Manual_team_defensive_adjustments,Manual_Player_Adjustments,NEW_TEAMS,fixtures_config, normalize_player_name, MAX_TEAM_PENALTY_RATE, MAX_PENALTY_TAKER_SHARE
from GenerateConfig import date_filter as config_date_filter

def Xmins(current_players):
    xmins=pd.read_csv("GenerateXmins.csv").iloc[:,1:]
    df=pd.read_csv(current_players)[["name"]]


    xmins = pd.read_csv("GenerateXmins.csv")
    if xmins.columns[0].startswith("Unnamed"):
        xmins = xmins.iloc[:, 1:]

    df = pd.read_csv(r"Raw_Data_25\current_players.csv")[["name"]]

    existing_names = set(xmins["name"])
    current_names  = set(df["name"])
    missing_names  = current_names - existing_names

    if missing_names:
        missing_df = pd.DataFrame({
            "name": list(missing_names),
            "minutes": 0})
        xmins_updated = pd.concat([xmins, missing_df], ignore_index=True)
        xmins_updated.to_csv("GenerateXmins.csv", index=False)
        
def next_opp(team, n_future, fixtures,kmeans,team_code,current_teams,position):
    fixtures=fixtures.copy()
    print(n_future)
    current_teams=current_teams.copy()
    filtered_fix = fixtures[(fixtures['team_a'] == team) | (fixtures['team_h'] == team)]
    filtered_fix = filtered_fix[
    filtered_fix["event"].astype(int).isin([int(x) for x in n_future])
]
    print(filtered_fix)
    fix_ids=filtered_fix["code"].values
    fix_percent=filtered_fix["probability"].values
    teams_dataset=pd.read_csv("Team_data_newest3.csv")
    undeerstat_threats=pd.read_csv("Team_threat.csv")

    GW_now=filtered_fix["event"].values[0]

    
    clusters=[]
    XGH=[]
    XGCH=[]
    XGA=[]
    XGCA=[]
    home=[]
    XGC_DEF=[]
    XGC_MID=[]
    XGC_FWD=[]
    own_XG=[]
    n_matches=[]
    played_XGC=[]
    played_XG=[]
    GW=[]
    opp_code=[]
    defcons=[]
    saves=[]
    goal_pos=[]
    ass_pos=[]
    Team_defcon=[]
    kl=0
    for k in range(len(filtered_fix)):
        
        GW_now=filtered_fix["event"].values[k]
        team_a=filtered_fix["team_a"].values[k]
        team_h=filtered_fix["team_h"].values[k]
        GW.append(GW_now)

        if(team_a==team):
            nxt_opp=team_h
            home.append(False)
        else:
            nxt_opp=team_a
            home.append(True)
        nxt_opp=int(nxt_opp)
        nxt_opp_code=current_teams[current_teams["id"]==nxt_opp]["code"].values[0]
        opp_code.append(nxt_opp_code)
            
            
        next_opp_data=teams_dataset[teams_dataset["code"]==nxt_opp_code]
        next_opp_newest_row = next_opp_data.sort_values(by="kickoff_time", ascending=False).iloc[0]
        nxt_oppstat=[next_opp_newest_row["XGH"],next_opp_newest_row["XGCH"],next_opp_newest_row["XGA"],next_opp_newest_row["XGCA"]]
        nxt_oppname=next_opp_newest_row["name"]
        opp_threat=undeerstat_threats[undeerstat_threats["opponent"]==nxt_oppname]
        opp_threat=opp_threat[opp_threat["pos_group"]==position]
        
        own_data=teams_dataset[teams_dataset["code"]==team_code]
        own_data_newest_row = own_data.sort_values(by="kickoff_time", ascending=False).iloc[0]
        if(team_a==team):
            own_XG.append(own_data_newest_row["XGA"])
            played_XGC.append(next_opp_newest_row["XGCH"])
            played_XG.append(next_opp_newest_row["XGH"])
        else:
            own_XG.append(own_data_newest_row["XGH"])
            played_XGC.append(next_opp_newest_row["XGCA"])
            played_XG.append(next_opp_newest_row["XGA"])
            
        cluster=kmeans.predict([nxt_oppstat])[0]
        clusters.append(cluster)
        XGH.append(next_opp_newest_row["XGH"])
        XGCH.append(next_opp_newest_row["XGCH"])
        XGA.append(next_opp_newest_row["XGA"])
        XGCA.append(next_opp_newest_row["XGCA"])
        XGC_DEF.append(next_opp_newest_row["XG_DEF"])
        XGC_FWD.append(next_opp_newest_row["XG_FORWARD"])
        XGC_MID.append(next_opp_newest_row["XG_MID"])
        defcons.append(next_opp_newest_row["Rolling_Defcon_against"])
        saves.append(next_opp_newest_row["Rolling_Saves_Against"])
        Team_defcon.append(own_data_newest_row["Rolling_Defcon_for"])
        if position in ["GK", "GKP"]:
            goal_pos.append(0)
            ass_pos.append(0)
        elif position in ["SUB"]:
            goal_pos.append(0.05)
            ass_pos.append(0.05)
        else:
            if(len(opp_threat)<1 or nxt_opp_code in NEW_TEAMS):
                        goal=undeerstat_threats[undeerstat_threats["pos_group"]==position]["Goal_Threat"].mean()
                        assist=undeerstat_threats[undeerstat_threats["pos_group"]==position]["Assist_Threat"].mean()
                        goal_pos.append(goal)
                        ass_pos.append(assist)
            else:
                # Goal_Threat/Assist_Threat already use the exact same
                # positional-share formula as Team_Positions.  Keep only the
                # player's main Understat position here; do not mix absolute
                # npxG/xA volume into a share-valued metric.
                goal_pos.append(opp_threat["Goal_Threat"].values[0])
                ass_pos.append(opp_threat["Assist_Threat"].values[0])
        kl+=1
    print(position)
    print(goal_pos)

    return clusters,home,n_matches,XGH,XGCH,XGA,XGCA,XGC_DEF,XGC_FWD,XGC_MID,own_XG,GW,played_XGC,played_XG,opp_code,defcons,saves,goal_pos,ass_pos,fix_ids,fix_percent,Team_defcon

import pandas as pd
from datetime import datetime

def team_data(
    current_teams,
    off_factors=None,        # e.g. {13: 1.10, 90: 0.95}
    def_factors=None,        # e.g. {40: 0.90, 102: 1.05}
    offense_cols=None,       # columns to scale for offense
    defense_cols=None,       # columns to scale for defense
):
    off_factors = Manual_team_offensive_adjustments
    def_factors = Manual_team_defensive_adjustments

    if offense_cols is None:
        offense_cols = [
            "XGH", "XGA", "XG_avg",
            "Rolling_Threat", "roll10_deep", "XG", "Rolling_XG",
            "Plain_GS_roll8", "Plain_GS_roll18", "Plain_GS_roll30",
            "Plain_XG_roll8", "Plain_XG_roll18", "Plain_XG_roll30",
            "Threat_roll8", "Threat_roll18", "Threat_roll30",
            "Offensive_Index",
        ]

    if defense_cols is None:
        defense_cols = [
            "XGCH", "XGCA", "XGC_avg",
            "Rolling_Threat_Against", "XGC", "Rolling_XGC",
            "Plain_GC_roll8", "Plain_GC_roll18", "Plain_GC_roll30",
            "Plain_XGC_roll8", "Plain_XGC_roll18", "Plain_XGC_roll30",
            "Threat_against_roll8", "Threat_against_roll18",
            "Threat_against_roll30",
            "Defensive_Index",
        ]
    current_teams = pd.read_csv(current_teams)
    teams_dataset = pd.read_csv("Team_data_newest2.csv")
    team_history = pd.read_csv("Team_data_transformed2.csv")

    current_teams["code_norm"] = current_teams["code"].astype(str).str.strip()
    teams_dataset["code_norm"] = teams_dataset["code"].astype(str).str.strip()
    team_history["code_norm"] = team_history["code"].astype(str).str.strip()

    # make sure numeric cols are numeric
    for col in set(offense_cols + defense_cols):
        if col in teams_dataset.columns:
            teams_dataset[col] = pd.to_numeric(teams_dataset[col], errors="coerce")

    # fill any missing codes with averages from representative teams (as you had)
    codes = current_teams["code_norm"].dropna().unique()
    existing_codes = set(teams_dataset["code_norm"].dropna().unique())
    missing_codes = [c for c in codes if c not in existing_codes]

    average_team_codes = [13, 90, 102, 40, 49,2,20,39,56]
    
    average_df = teams_dataset[teams_dataset["code"].isin(average_team_codes)]
    numeric_cols = [
            "XG","XGC","was_home","opponent","Clean_Sheet","Result",
            "Threat","Threat_against","XG_DEF","XG_MID","XG_FORWARD",
            "XGA","XGCA","XGH","XGCH","XG_avg","XGC_avg",
            "Rolling_Threat","Rolling_Threat_Against","XG_slope","XGC_slope","Elo_Rating","Rolling_XG","Rolling_XGC",
            "Plain_GS_roll18","Plain_GS_roll30","Plain_GC_roll18","Plain_GC_roll30","Plain_GS_roll8","Plain_GC_roll8",
            "Plain_XG_roll8","Plain_XG_roll18","Plain_XG_roll30", "Plain_XGC_roll8","Plain_XGC_roll18","Plain_XGC_roll30",
            "Threat_roll8","Threat_roll18","Threat_roll30","Threat_against_roll8","Threat_against_roll18","Threat_against_roll30",
            "Offensive_Index", "Defensive_Index","Rolling_Saves", "Rolling_ict_index","Rolling_Defcon_for", "Rolling_Defcon_against",
            "Rolling_ICT_Against","Rolling_Saves_Against", "XG_pred_rolling_error", "XGC_pred_rolling_error","roll10_deep","roll10_xpts"
            
        ]
    if missing_codes:
        
        col_means = average_df[numeric_cols].mean(numeric_only=True)

        synthetic_rows = []
        for code in missing_codes:
            row_info = current_teams.loc[current_teams["code_norm"] == code].iloc[0]
            synthetic = {
                "name":         row_info["name"],
                "code":         row_info["code"],
                "code_norm":    code,
                "id":           row_info["id"],
                "kickoff_time": datetime.today(),
            }
            for col in numeric_cols:
                if col in col_means:
                    synthetic[col] = col_means[col]
            synthetic_rows.append(synthetic)
    

        teams_dataset = pd.concat([teams_dataset, pd.DataFrame(synthetic_rows)], ignore_index=True)
    # Blend toward representative-team averages for teams with short history.
    team_codes_str = set(current_teams["code_norm"].dropna().unique())
    codes = teams_dataset["code_norm"]
    mask = codes.isin(team_codes_str)

    history_counts = (
        team_history["code_norm"]
        .value_counts(dropna=False)
        .to_dict()
    )

    if not mask.any():
        print("No matching team codes in teams_dataset")
    else:
        cols = [c for c in numeric_cols if c in average_df.columns and c in teams_dataset.columns]

        avg_num = average_df[cols].apply(pd.to_numeric, errors="coerce")
        col_means = avg_num.mean()
        col_means = col_means.reindex(cols)
        col_means = col_means.fillna(0)

        for team_code in team_codes_str:
            team_mask = codes.eq(team_code)
            if not team_mask.any():
                continue

            team_len = int(history_counts.get(team_code, 0))
            current_weight = min(1.0, team_len / 15.0)
            avg_weight = 1.0 - current_weight

            current_values = (
                teams_dataset.loc[team_mask, cols]
                .apply(pd.to_numeric, errors="coerce")
                .fillna(0.0)
                .to_numpy(dtype=float)
            )
            teams_dataset.loc[team_mask, cols] = (
                col_means.values * avg_weight + current_values * current_weight
            )

    # ---- APPLY TEAM-SPECIFIC MULTIPLIERS ----
    def _apply_factors(df, factors, cols,is_offensive):
        cols = [c for c in cols if c in df.columns]  # only existing cols
        if not cols or not factors:
            return df
        mask = df["code"].isin(factors.keys())
        # per-row multiplier vector
        mult = df.loc[mask, "code"].map(factors)
        df.loc[mask, cols] = df.loc[mask, cols].mul(mult.values, axis=0)
        other_cols=["roll10_xpts"]
        if(is_offensive==1):
            mult2=mult
            
            df.loc[mask, other_cols] = df.loc[mask, other_cols].mul(mult2.values, axis=0)
        else:
            mult2=1/mult
            df.loc[mask, other_cols] = df.loc[mask, other_cols].mul(mult2.values, axis=0)
        return df

    teams_dataset = _apply_factors(teams_dataset, off_factors, offense_cols,1)
    teams_dataset = _apply_factors(teams_dataset, def_factors, defense_cols,0)

    teams_dataset = teams_dataset.drop(columns=["code_norm"], errors="ignore")

    teams_dataset.to_csv("Team_data_newest3.csv", index=False)
    return teams_dataset



import pandas as pd
import numpy as np

def add_team_share_per90(
    minutes_col: str = "average_minutes",
    team_col: str = "Team",
    name_col: str = "name",
    gw_col: str = "GW",
    per: int = 80,
    share_suffix: str = "_share",
    add_percent: bool = False,
    percent_suffix: str = "_share_pct",
    round_pct: int = 2,
    metric_is_per90: bool = True,   # set False if your metrics are raw (not per-90)
) -> pd.DataFrame:
    """
    Compute team share per metric **per GW** so that varying minutes per player per GW are respected.

    If metric_is_per90=True (default):
        row_contrib = metric_value * (minutes / per)
      (e.g., a per-90 rate scaled by that row's minutes)

    If metric_is_per90=False (raw metric per row):
        row_contrib = metric_value
      (you can change this to (metric/minutes)*per * (minutes/per) = metric if needed)

    The team share for a player's row is:
        player_contrib(team, name, GW) / sum_contrib(team, GW)

    The share is attached back to every original row.
    """
    df = pd.read_csv("Player_Prediction_set.csv")

    # Ensure the GW column exists and is string (helps with joins/pivots)
    if gw_col not in df.columns:
        raise ValueError(f"Column '{gw_col}' not found in Player_Prediction_set.csv")
    df[gw_col] = df[gw_col].astype(str)

    # Metrics to process
    metrics = [
        "Rolling_adjusted_XG","rolling_Threat","Rolling_adjusted_XA",
        "Rolling_creativity","Rolling_adjusted_BPS","rolling_XG","rolling_XA","Share_of_XG","Share_of_XA", "rolling_Adjusted_XG_historic","rolling_Adjusted_XA_historic"
        ,"Threat_Mean","Creativity_Mean","rolling_Goal_min","rolling_Assist_min","Rolling_adjusted_XG_per90","Rolling_adjusted_XA_per90"
        ,"Rolling_adjusted_Threat_per90","Rolling_adjusted_creativity_per90","Big_Chances","Big_Chances_Created","Rolling_adjusted_XA_per90_both","Rolling_adjusted_XG_per90_both","Goal_Statistics","Assist_Statistics"
    ]
    

    for m in metrics:
        if m not in df.columns:
            raise ValueError(f"Metric column '{m}' not found in Player_Prediction_set.csv")

    # Work on a copy
    out = df.copy()

    # Remove previously-generated share columns so reruns stay idempotent.
    generated_cols = []
    for metric in metrics:
        share_col = f"{metric}{share_suffix}"
        generated_cols.extend([share_col, f"{share_col}_x", f"{share_col}_y"])
        if add_percent:
            pct_col = f"{metric}{percent_suffix}"
            generated_cols.extend([pct_col, f"{pct_col}_x", f"{pct_col}_y"])
    existing_generated_cols = [col for col in generated_cols if col in out.columns]
    if existing_generated_cols:
        out = out.drop(columns=existing_generated_cols)

    # Minutes sanity
    out[minutes_col] = pd.to_numeric(out[minutes_col], errors="coerce").fillna(0.0)
    # Avoid divide-by-zero
    safe_minutes = out[minutes_col].replace(0, np.nan)

    for metric in metrics:
        # Per-row contribution for this metric
        if metric_is_per90:
            # metric is per-90, scale by minutes/per
            contrib = out[metric].astype(float) * (out[minutes_col].astype(float) / float(per)).clip(upper=1.0) 
        else:
            # metric is already a raw amount per row (not per-90)
            contrib = out[metric].astype(float)

        contrib_col = f"{metric}_contrib"
        out[contrib_col] = contrib.fillna(0.0)

        # Aggregate to (team, GW, player)
        player_gw_contrib = (
            out.groupby([team_col, gw_col, name_col], as_index=False)[contrib_col]
               .sum()
               .rename(columns={contrib_col: "player_contrib"})
        )

        # Team total per (team, GW)
        team_gw_total = (
            player_gw_contrib.groupby([team_col, gw_col], as_index=False)["player_contrib"]
                             .sum()
                             .rename(columns={"player_contrib": "team_total"})
        )

        # Join team totals back to player_gw
        player_gw_contrib = player_gw_contrib.merge(team_gw_total, on=[team_col, gw_col], how="left")

        # Compute share (guard against zero)
        share_col = f"{metric}{share_suffix}"
        player_gw_contrib[share_col] = np.where(
            player_gw_contrib["team_total"] > 0,
            player_gw_contrib["player_contrib"] / (player_gw_contrib["team_total"]*0.9),
            0.0
        )

        # Attach share back to every original row matching (team, GW, player)
        out = out.merge(
            player_gw_contrib[[team_col, gw_col, name_col, share_col]],
            on=[team_col, gw_col, name_col],
            how="left"
        )

        # Optional percent column
        if add_percent:
            pct_col = f"{metric}{percent_suffix}"
            out[pct_col] = (out[share_col].fillna(0.0) * 100.0).round(round_pct)

        # Clean scratch cols for next loop
        out.drop(columns=[contrib_col], inplace=True)

    # Save & return
    out.to_csv("Player_Prediction_set.csv", index=False)
    return out

def Fixture_Config(fixture_path):
    import re
    # --- 1) Config (the "first" format you asked for) ---
    

    # --- 2) Load CSV ---
    path = fixture_path
    df = pd.read_csv(path)

    # --- 3) Find the fixture-id column automatically (so it works even if name differs) ---
    possible_id_cols = ["code"]
    fixture_col = next((c for c in possible_id_cols if c in df.columns), None)
    if fixture_col is None:
        raise ValueError(
            f"Could not find a fixture id column. Tried {possible_id_cols}. "
            f"Available columns: {list(df.columns)}"
        )

    # Ensure consistent type for matching (strings)
    df[fixture_col] = df[fixture_col].astype(str)

    # --- 4) Ensure probability column exists; default 1 for all rows ---
    PROB_COL = "probability"
    if PROB_COL not in df.columns:
        df[PROB_COL] = 1.0
    else:
        df[PROB_COL] = df[PROB_COL].fillna(1.0)

    # --- 5) Expand affected fixtures into multiple rows (one per GW) ---
    expanded_rows = []
    affected_ids = set(fixtures_config.keys())

    # Split df into affected and unaffected
    affected_mask = df[fixture_col].isin(affected_ids)
    df_unaffected = df.loc[~affected_mask].copy()
    df_unaffected[PROB_COL] = 1.0  # explicitly set to 1 for unaffected

    df_affected = df.loc[affected_mask].copy()

    def gw_to_event(gw_str: str):
        """
        Convert 'GW22' / 'GW 22' -> 22 (int).
        If no digits found, returns original string.
        """
        m = re.search(r"(\d+)", str(gw_str))
        return int(m.group(1)) if m else gw_str

    # For each affected fixture row in the CSV, create new rows per config GW
    for _, row in df_affected.iterrows():
        fix_id = row[fixture_col]
        options = fixtures_config.get(fix_id, [])

        for opt in options:
            new_row = row.copy()
            new_row["event"] = gw_to_event(opt["gw"])   # set event to the GW number
            new_row[PROB_COL] = float(opt["probability"])
            expanded_rows.append(new_row)

    # Build final df: unaffected + expanded
    df_final = pd.concat([df_unaffected, pd.DataFrame(expanded_rows)], ignore_index=True)

    # --- 6) (Optional but recommended) sanity-check: probabilities per fixture sum to ~1 for affected fixtures ---
    # You can comment this out if you don’t want it.
    prob_sums = df_final[df_final[fixture_col].isin(affected_ids)].groupby(fixture_col)[PROB_COL].sum()
    bad = prob_sums[(prob_sums - 1.0).abs() > 1e-6]
    if len(bad) > 0:
        raise ValueError(f"Probabilities do not sum to 1 for: {bad.to_dict()}")
    df_final = df_final.sort_values(by="code", ascending=True)
    # --- 7) Save result ---
    out_path = r"Fantasy_season_Fixtures_EXPANDED.csv"
    df_final.to_csv(out_path, index=False)






    
def GeneratePlayerData(time_list, fixture_path, current_player_path, current_teams_path):
    import ast
    import numpy as np
    import pandas as pd
    import joblib

    # --- helpers for list parsing / weighting ---
    def _as_list(x, default):
        if isinstance(x, list):
            return x
        if pd.isna(x):
            return default
        if isinstance(x, str):
            s = x.strip()
            try:
                v = ast.literal_eval(s)  # handles "['DM','CM']"
                return v if isinstance(v, list) else default
            except Exception:
                if "|" in s:  # optional alt format
                    return s.split("|")
        return default

    def _normalize_weights(w):
        w = np.array(w, dtype=float)
        w[~np.isfinite(w)] = 0.0
        s = float(w.sum())
        if s <= 0:
            return np.array([1.0], dtype=float)
        return w / s

    def _default_pos_pairs_for_fpl_position(fpl_position):
        position_map = {
            "GKP": [("GK", 1.0)],
            "DEF": [("CB", 0.45), ("DL", 0.275), ("DR", 0.275)],
            "MID": [("MC", 0.35), ("AMC", 0.2), ("DM", 0.15), ("LW", 0.15), ("RW", 0.15)],
            "FWD": [("FW", 0.85), ("AMC", 0.15)],
        }
        return position_map.get(str(fpl_position).upper(), [("SUB", 1.0)])

    def _candidate_understat_positions(main_pos, fpl_position):
        pairs = _default_pos_pairs_for_fpl_position(fpl_position)
        candidate_positions = []

        if pd.notna(main_pos):
            main_pos_str = str(main_pos).strip().upper()
            if main_pos_str and main_pos_str != "SUB":
                candidate_positions.append(main_pos_str)

        for pos_value, _ in pairs:
            pos_str = str(pos_value).strip().upper()
            if pos_str and pos_str not in candidate_positions:
                candidate_positions.append(pos_str)

        return candidate_positions or ["SUB"]

    def _select_no_history_profile_cluster(profile_source, team_code, position, main_pos):
        source = profile_source.copy()
        if source.empty:
            return source

        if "average_minutes" in source.columns:
            source["average_minutes"] = pd.to_numeric(source["average_minutes"], errors="coerce").fillna(0.0)
            active_source = source[source["average_minutes"] > 0].copy()
            if not active_source.empty:
                source = active_source

        understat_positions = _candidate_understat_positions(main_pos, position)
        position_values = ["GK", "GKP"] if position in ["GK", "GKP"] else [position]

        candidate_masks = [
            (source["Team"] == team_code) & (source["Understat_pos"].astype(str).str.upper().isin(understat_positions)),
            (source["Team"] == team_code) & (source["position"].isin(position_values)),
            source["Understat_pos"].astype(str).str.upper().isin(understat_positions),
            source["position"].isin(position_values),
        ]

        for mask in candidate_masks:
            cluster = source[mask].copy()
            if not cluster.empty:
                return cluster

        return source.iloc[0:0].copy()

    def _mean_numeric_profile(profile_df, columns):
        if not columns:
            return pd.Series(dtype=float)
        if profile_df.empty:
            return pd.Series(index=columns, dtype=float)

        numeric_profile = (
            profile_df
            .reindex(columns=columns)
            .replace(["nan", "NaN", "None", ""], np.nan)
            .replace([np.inf, -np.inf], np.nan)
            .apply(pd.to_numeric, errors="coerce")
        )
        return numeric_profile.mean().reindex(columns)

    def _weighted_understat_for_player(name, team_code, understat_pos, understat_team, fpl_position=None):
        """
        Returns:
          main_pos (str),
          understat_posxg (float),
          understat_posxg_share (float),
          understat_posxa (float),
          understat_posxa_share (float)
        """

        pos_row = understat_pos.loc[
            understat_pos["fpl_name"] == name,
            ["Matched_Pos_List", "Matched_Pos_Pct_List"]
        ]

        if pos_row.empty:
            fallback_pairs = _default_pos_pairs_for_fpl_position(fpl_position)
            pos_list = [p for p, _ in fallback_pairs]
            pct_list = [w for _, w in fallback_pairs]
        else:
            pos_list = _as_list(pos_row["Matched_Pos_List"].iloc[0], ["SUB"])
            pct_list = _as_list(pos_row["Matched_Pos_Pct_List"].iloc[0], [1.0])

        pairs = [
            (p, w)
            for p, w in zip(pos_list, pct_list)
            if str(p).upper() != "SUB"
        ]

        if not pairs:
            fallback_pairs = _default_pos_pairs_for_fpl_position(fpl_position)
            pairs = [(p, w) for p, w in fallback_pairs if str(p).upper() != "SUB"]
            if not pairs:
                pairs = [("SUB", 1.0)]

        pos_list, pct_list = zip(*pairs)
        pos_list = list(pos_list)
        w = _normalize_weights(pct_list)

        main_pos = pos_list[int(np.argmax(w))] if pos_list else "SUB"

        # =========================
        # 1. Try current team + weighted positions
        # =========================

        team_pos = understat_team[
            (understat_team["Team_code"] == team_code) &
            (understat_team["pos_group"].isin(pos_list))
        ].copy()

        fallback_used = False

        if not team_pos.empty:
            available = set(team_pos["pos_group"].tolist())

            pairs2 = [
                (p, wi)
                for p, wi in zip(pos_list, w)
                if p in available
            ]

            if pairs2:
                pos_list2, w2 = zip(*pairs2)
                pos_list = list(pos_list2)
                w = _normalize_weights(w2)
                main_pos = pos_list[int(np.argmax(w))]
                team_pos = team_pos[
                    team_pos["pos_group"].isin(pos_list)
                ].copy()
            else:
                team_pos = pd.DataFrame()

        # =========================
        # 2. Try current team + main position
        # =========================

        if team_pos.empty:
            team_pos = understat_team[
                (understat_team["Team_code"] == team_code) &
                (understat_team["pos_group"] == main_pos)
            ].copy()

            if not team_pos.empty:
                team_pos["__w"] = 1.0
                wsum = 1.0

        # =========================
        # 3. Fallback: all teams + weighted positions
        # =========================

        if team_pos.empty:
            fallback_used = True

            team_pos = understat_team[
                understat_team["pos_group"].isin(pos_list)
            ].copy()

            if not team_pos.empty:
                available = set(team_pos["pos_group"].tolist())

                pairs2 = [
                    (p, wi)
                    for p, wi in zip(pos_list, w)
                    if p in available
                ]

                if pairs2:
                    pos_list2, w2 = zip(*pairs2)
                    pos_list = list(pos_list2)
                    w = _normalize_weights(w2)
                    main_pos = pos_list[int(np.argmax(w))]
                    team_pos = team_pos[
                        team_pos["pos_group"].isin(pos_list)
                    ].copy()

                    pos_to_w = {
                        p: float(wi)
                        for p, wi in zip(pos_list, w)
                    }

                    team_pos["__w"] = team_pos["pos_group"].map(pos_to_w).fillna(0.0)
                    wsum = float(team_pos["__w"].sum())

                    if wsum <= 0:
                        team_pos["__w"] = 1.0
                        wsum = float(team_pos["__w"].sum())

        # =========================
        # 4. Fallback: all teams + main_pos
        # =========================

        if team_pos.empty:
            fallback_used = True

            team_pos = understat_team[
                understat_team["pos_group"] == main_pos
            ].copy()

            if not team_pos.empty:
                team_pos["__w"] = 1.0
                wsum = float(team_pos["__w"].sum())

        # =========================
        # 5. Nothing found
        # =========================

        if team_pos.empty:
            return main_pos, 0.0, 0.0, 0.0, 0.0

        # =========================
        # Normal team-specific weighting
        # =========================

        if "__w" not in team_pos.columns:
            pos_to_w = {
                p: float(wi)
                for p, wi in zip(pos_list, w)
            }

            team_pos["__w"] = team_pos["pos_group"].map(pos_to_w).fillna(0.0)
            wsum = float(team_pos["__w"].sum())

            if wsum <= 0:
                team_pos["__w"] = 1.0
                wsum = float(team_pos["__w"].sum())

        def wavg(col):
            return float(
                (
                    team_pos[col].fillna(0.0) *
                    team_pos["__w"]
                ).sum() / wsum
            )

        # Blend the historical Understat position foundation with the
        # existing team-position model after applying the player's position
        # weights. Keep single-column fallbacks for older generated files.
        if {"Understat_XG", "XGIndex"}.issubset(team_pos.columns):
            posxg = 0.6 * wavg("Understat_XG") + 0.4 * wavg("XGIndex")
        elif "Understat_XG" in team_pos.columns:
            posxg = wavg("Understat_XG")
        else:
            posxg = wavg("XGIndex")

        if {"Understat_XA", "XAIndex"}.issubset(team_pos.columns):
            posxa = 0.6 * wavg("Understat_XA") + 0.4 * wavg("XAIndex")
        elif "Understat_XA" in team_pos.columns:
            posxa = wavg("Understat_XA")
        else:
            posxa = wavg("XAIndex")

        if {"Understat_Goal_Index_Share", "Goal_Position_Share"}.issubset(team_pos.columns):
            posxg_share = (
                0.5 * wavg("Understat_Goal_Index_Share")
                + 0.5 * wavg("Goal_Position_Share")
            )
        elif "Understat_Goal_Index_Share" in team_pos.columns:
            posxg_share = wavg("Understat_Goal_Index_Share")
        elif "Goal_Position_Share" in team_pos.columns:
            posxg_share = wavg("Goal_Position_Share")
        else:
            posxg_share = float(
                (
                    (
                        (
                            team_pos["Rolling_XG_Share"].fillna(0.0) * 0.65
                            + 0.35 * team_pos["Rolling_Shots_Share"].fillna(0.0)
                        ) * 0.6
                        + 0.4 * team_pos["Rolling_XG_Share2"].fillna(0.0)
                    )
                    * team_pos["__w"]
                ).sum() / wsum
            )

        if {"Assist_Position_Share", "Understat_Assist_Index_Share"}.issubset(team_pos.columns):
            posxa_share = (
                0.5 * wavg("Assist_Position_Share")
                + 0.5 * wavg("Understat_Assist_Index_Share")
            )
        elif "Understat_Assist_Index_Share" in team_pos.columns:
            posxa_share = wavg("Understat_Assist_Index_Share")
        elif "Assist_Position_Share" in team_pos.columns:
            posxa_share = wavg("Assist_Position_Share")
        else:
            posxa_share = float(
                (
                    (
                        (
                            team_pos["Rolling_XA_Share"].fillna(0.0) * 0.65
                            + 0.35 * team_pos["Rolling_KeyPasses_Share"].fillna(0.0)
                        ) * 0.6
                        + 0.4 * team_pos["Rolling_XA_Share2"].fillna(0.0)
                    )
                    * team_pos["__w"]
                ).sum() / wsum
            )

        return main_pos, posxg, posxg_share, posxa, posxa_share

    # -----------------------------
    # Your existing setup
    # -----------------------------
    #Xmins(current_player_path)
    Fixture_Config(fixture_path)

    current_data = pd.read_csv("Player_future.csv").iloc[:, 1:]
    fixture_data = pd.read_csv("Fantasy_season_Fixtures_EXPANDED.csv").iloc[:, 1:]
    current_players = pd.read_csv(current_player_path).iloc[:, 1:]
    current_teams = pd.read_csv(current_teams_path)
    season_data = pd.read_csv("Unwanted_players.csv").iloc[:, 1:]
    understat_pos = pd.read_csv("Generate_Player_Matches.csv")
    understat_team = pd.read_csv("Team_Positions_transformed_Newest.csv")
    team_pen_data = pd.read_csv("Team_Penalties.csv")
    pen_takers = pd.read_csv("GeneratePenTakers.csv")
    player_shots = pd.read_csv("Bronze/Understat_Playershots.csv")
    player_assists = pd.read_csv("Bronze/Understat_PlayerAssist.csv")
    kmeans = joblib.load('kmeans_Groundmodel.pkl')
    history_data = pd.read_csv("testML4.csv").iloc[:, 1:]
    xmins = pd.read_csv("GenerateXmins2.csv")
    xmins["GW"] = xmins["GW"].astype(int)
    new_team_cluster = Manual_Player_Adjustments

    current_players["name"] = current_players["name"].apply(normalize_player_name)
    xmins["name"] = xmins["name"].apply(normalize_player_name)

    names = current_players["name"].unique()
    Future_dataframe = pd.DataFrame()
    missing_player = []
    Players_without_history=[]

    def _risk_from_rolling_team_minutes(player_df: pd.DataFrame) -> float:
        """Understat weight based on accumulated team minutes for the player."""
        if player_df.empty or "Rolling_Team_Minutes" not in player_df.columns:
            rolling_team_minutes = 0.0
        else:
            value = pd.to_numeric(
                pd.Series([player_df["Rolling_Team_Minutes"].iloc[0]]),
                errors="coerce",
            ).iloc[0]
            rolling_team_minutes = 0.0 if pd.isna(value) else max(0.0, float(value))
        return 1.0 - min(0.75, rolling_team_minutes / 1300.0)

    for name in names:
        player_risiko = 0.25
        print(name)
        
        

        if config_date_filter is None:
            player_row = current_data[
                current_data["name"].str.lower() == name.lower()
            ]
        
        else:
            filter_date = pd.to_datetime(config_date_filter, utc=True)
        
            history_data = history_data.copy()
            history_data["kickoff_time_parsed"] = pd.to_datetime(
                history_data["kickoff_time"],
                format="mixed",
                utc=True,
                errors="coerce"
            )
        
            player_row = (
                history_data[
                    (history_data["name"].str.lower() == name.lower()) &
                    (history_data["kickoff_time_parsed"] < filter_date)
                ]
                .sort_values("kickoff_time_parsed", ascending=False)
                .head(1)
            )
                    
            print(player_row)
        rel_player_player = current_players[current_players["name"] == name]
        history_player = history_data[history_data["name"] == name]
        player_pen_takers = pen_takers[pen_takers["name"] == name]
        playerMins = xmins[xmins["name"] == name]

        if rel_player_player.empty:
            continue

        player_code = rel_player_player["code"].values[0]
        team_id = rel_player_player["team"].values[0]
        team_code = rel_player_player["team_code"].values[0]
        element_type = rel_player_player["element_type"].values[0]
        
        team_pens=team_pen_data[team_pen_data["code"] == team_code]

        # Shot/assist data
        shot_data = player_shots[player_shots["Shot_player_code"] == player_code].copy()
        assist_data = player_assists[player_assists["Assist_player_code"] == player_code].copy()


        if len(assist_data)<5:
            big_chances_created = 0.15
        else:
            newest_row_ass = assist_data.sort_values("date").tail(1).iloc[0]
            bcc_rm = newest_row_ass.get("bc_created_rm25", np.nan)
            big_chances_created = 0.15 if pd.isna(bcc_rm) else bcc_rm

        if len(shot_data)<5:
            big_chances = 0.2
            goal_conv = 1
        else:
            newest_row = shot_data.sort_values("date").tail(1).iloc[0]
            bc_rm20 = newest_row.get("big_chance_rate_rm20", np.nan)
            bc_ewm  = newest_row.get("big_chance_rate_ewm", np.nan)

            if pd.isna(bc_rm20) and pd.isna(bc_ewm):
                big_chances = 0.2
            elif pd.isna(bc_rm20):
                big_chances = bc_ewm
            elif pd.isna(bc_ewm):
                big_chances = bc_rm20
            else:
                big_chances = 0.5 * bc_rm20 + 0.5 * bc_ewm

            goal_conv = 1 + newest_row.get("Shot_conversion_sum_rm20", 1)
            if pd.isna(goal_conv):
                goal_conv = 1
  

        
        #Minutes
        
        mins_lookup = (
            playerMins[["name", "GW", "Final_minutes_Adjusted"]]
            .rename(columns={"Final_minutes_Adjusted": "average_minutes"})
            .set_index(["name", "GW"])
        )
        minutes = playerMins["Final_minutes_Adjusted"].values


        #Penalty Data

        if(len(team_pens)<1):
            player_team_pen_data=0.1
        else:
            player_team_pen_data = pd.to_numeric(
                pd.Series([team_pens["Penalty"].values[0]]), errors="coerce"
            ).fillna(0.1).iloc[0]
        player_team_pen_data = float(
            np.clip(player_team_pen_data, 0.0, MAX_TEAM_PENALTY_RATE)
        )
            
        pen_number = 0 if len(player_pen_takers) == 0 else player_pen_takers["Is_taker"].values[0]
        pen_number = pd.to_numeric(
            pd.Series([pen_number]), errors="coerce"
        ).fillna(0.0).iloc[0]
        pen_number = float(
            np.clip(pen_number, 0.0, MAX_PENALTY_TAKER_SHARE)
        )


        #Position
        
        if element_type == 1:
            position = 'GKP'
        elif element_type == 2:
            position = 'DEF'
        elif element_type == 3:
            position = 'MID'
        else:
            position = 'FWD'

        if element_type == 5:
            continue
        player_row["position"] = position
        
        
        main_pos, posxg, posxg_share, posxa, posxa_share = _weighted_understat_for_player(
            name=name,
            team_code=team_code,
            understat_pos=understat_pos,
            understat_team=understat_team,
            fpl_position=position,
        )

        if len(player_row) < 1:
            missing_player.append(name)
            Players_without_history.append([name,team_code,player_code,position,main_pos,minutes,team_id,pen_number,player_team_pen_data])
            continue

        """
        # Hvis player mangeler
        if len(player_row) < 1:
            player_risiko = 0.8
            missing_player.append(name)
            current_player_season = season_data[season_data["Name"] == name]
            has_history = 0
            if len(current_player_season) > 4:
                average_minutes = current_player_season["Average_minutes"].values[0]
                has_history = 1

            player_cluster = current_data[
                (current_data["position"] == position) &
                (current_data["Team"] == team_code) &
                (current_data["minutes"].sum() >= 1000)
            ]
            if name in new_players_cluster:
                members = new_players_cluster[name]
                player_cluster = current_data[current_data["name"].isin(members)]
            if len(player_cluster) == 0:
                player_cluster = current_data[
                    (current_data["position"] == position) &
                    (current_data["Team"].isin([40, 20, 13, 102, 90, 49]))
                ]
            player_cluster = player_cluster.replace([np.inf, -np.inf], 0).fillna(0)

            exclude_columns = ["kickoff_time", "season", "position", "Team", "name", "gamepos"]
            own_new_row = player_cluster.iloc[0, :].copy()
            own_new_row["name"] = name
            own_new_row["Team"] = team_code
            own_new_row["position"] = position

            columns_to_average = [col for col in player_cluster.columns if col not in exclude_columns]
            own_new_row[columns_to_average] = player_cluster[columns_to_average].mean() * 1
            own_new_row["Average_Overscore"] = 1
            own_new_row["Average_OverAssist"] = 1
            own_new_row["TP_std_20"] = 3

            if has_history == 1:
                own_new_row["average_minutes"] = average_minutes
            else:
                own_new_row["average_minutes"] = 90 if (player_row2["now_cost"].values[0] > 65) else 40

            player_row = pd.DataFrame([own_new_row])
            """

        pd.DataFrame(missing_player).to_csv("MIssing_players.csv", index=False)

        player_row["CBI"] = 0
        player_row["Average_Reference_Players"] = ""


        # Upcomming
        clusters, home, n_matches, XGH, XGCH, XGA, XGCA, XGC_DEF, XGC_FWD, XGC_MID, own_XG, GW, played_XGC, played_XG, opp_code, defcons,saves, goal_pos, ass_pos, fix_ids, fix_percent,Team_defcon = next_opp(
            team_id, time_list, fixture_data, kmeans, team_code, current_teams, main_pos
        )

        # -----------------------------
        # rest of your logic (mostly unchanged)
        # -----------------------------
        exclude_columns = [
            "kickoff_time", "season", "position", "Team", "name", "gamepos", "CBI",
            "Average_Reference_Players",
        ]
        overscore = goal_conv
        overassist = player_row["Average_OverAssist"].values[0]
        columns_to_average = [col for col in player_row.columns if col not in exclude_columns]
        
        history_data["kickoff_time_parsed"] = pd.to_datetime(
                history_data["kickoff_time"],
                format="mixed",
                utc=True,
                errors="coerce"
            )
        
        filtered = (
            history_data[
                (history_data["name"].str.lower() == name.lower()) 
            ]
            .sort_values("kickoff_time_parsed", ascending=False)
        )
        filtered["minutes"] = pd.to_numeric(filtered["minutes"], errors="coerce").fillna(0.0)
        filtered["defcon_avg_numeric"] = pd.to_numeric(filtered["defcon_avg"], errors="coerce")

        defcon_rows = filtered["defcon_avg"].notna().sum()
        positive_defcon_rows = int((filtered["defcon_avg_numeric"].fillna(0.0) > 0).sum())
        sum_minutes = filtered["minutes"].sum()
        own_data_weight = min(1.0, sum_minutes / (90 * 10))

        if sum_minutes < (90 * 10):
            if team_code in NEW_TEAMS:
                reference_team_codes = [13, 90, 102, 40, 49, 2, 20, 39, 56, 11, 54] 
                select_players=10
            else:
                reference_team_codes = [team_code]
                select_players=4


            position_values = ["GK", "GKP"] if position in ["GK", "GKP"] else [position]
            candidate_rows = history_data[
                (history_data["Team"].isin(reference_team_codes)) &
                (history_data["position"].isin(position_values)) &
                (history_data["name"].astype(str).str.lower() != str(name).lower())
            ].copy()
            candidate_rows["minutes"] = pd.to_numeric(candidate_rows["minutes"], errors="coerce").fillna(0.0)
            candidate_rows = candidate_rows.dropna(subset=["name", "kickoff_time_parsed"])

            # Rank candidates by newest available row first, then by total
            # minutes in each candidate's latest seven historical rows. The
            # current player is always excluded.
            recent_candidate_rows = (
                candidate_rows
                .sort_values(["name", "kickoff_time_parsed"], ascending=[True, False])
                .groupby("name", group_keys=False, sort=False)
                .head(7)
            )
            candidate_ranking = (
                recent_candidate_rows
                .groupby("name", as_index=False)
                .agg(
                    reference_minutes=("minutes", "sum"),
                    latest_reference_match=("kickoff_time_parsed", "max"),
                )
                .sort_values(
                    ["latest_reference_match", "reference_minutes", "name"],
                    ascending=[False, False, True],
                )
            )
            eligible_names = candidate_ranking.head(select_players)["name"].tolist()

            if eligible_names:
                reference_source = history_data[
                    (history_data["name"].isin(eligible_names))
                ].copy()

                # The current player's profile already contains the latest
                # rolling values from Player_future.csv.  Keep those as the
                # player's side of the blend, and use one (latest) historical
                # profile per reference player on the other side.  Averaging
                # all historical snapshots here would count old rolling
                # values repeatedly and can heavily inflate short histories.
                latest_reference_source = (
                    reference_source
                    .dropna(subset=["name", "kickoff_time_parsed"])
                    .sort_values(
                        ["name", "kickoff_time_parsed"],
                        ascending=[True, False],
                    )
                    .drop_duplicates(subset=["name"], keep="first")
                )

                # Average every numeric model column shared by the historical
                # reference profiles, then blend that average with the current
                # value from Player_future.csv. Identity/context keys and the
                # two sample-size controls must remain player-specific.
                protected_numeric_columns = {
                    "element",
                    "fixture",
                    "opponent_team",
                    "opponent_code",
                    "season",
                    "Team",
                    "Rolling_Team_Rows",
                    "Rolling_Team_Minutes",
                }
                shared_columns = [
                    col for col in player_row.columns
                    if col in latest_reference_source.columns
                    and col not in protected_numeric_columns
                ]

                numeric_columns = []
                own_numeric = {}
                reference_numeric = {}
                for col in shared_columns:
                    own_values = pd.to_numeric(player_row[col], errors="coerce")
                    reference_values = pd.to_numeric(
                        latest_reference_source[col],
                        errors="coerce",
                    )
                    if own_values.notna().any() or reference_values.notna().any():
                        numeric_columns.append(col)
                        own_numeric[col] = (
                            own_values.dropna().iloc[0]
                            if own_values.notna().any()
                            else np.nan
                        )
                        reference_numeric[col] = reference_values.mean()

                if numeric_columns:
                    own_means = pd.Series(own_numeric).reindex(numeric_columns)
                    reference_means = pd.Series(reference_numeric).reindex(numeric_columns)
                    own_for_blend = own_means.fillna(reference_means)
                    reference_for_blend = reference_means.fillna(own_means)
                    blended_means = (
                        own_data_weight * own_for_blend
                        + (1.0 - own_data_weight) * reference_for_blend
                    )
                    player_row[numeric_columns] = blended_means.values

                player_row["Average_Reference_Players"] = "; ".join(
                    str(reference_name) for reference_name in eligible_names
                )
                 

        if name in new_team_cluster:
            members = new_team_cluster[name]
            cluster_df = current_data[current_data["name"].isin(members)]
            cluster_means = cluster_df[columns_to_average].mean()
            player_row[columns_to_average] = 0.5 * player_row[columns_to_average] + 0.5 * cluster_means

        if positive_defcon_rows < 6:
            current_defcon_avg = pd.to_numeric(
                pd.Series([
                    player_row["defcon_avg"].iloc[0] if "defcon_avg" in player_row.columns and not player_row.empty else np.nan
                ]),
                errors="coerce",
            ).iloc[0]
            if position == "DEF" and pd.notna(current_defcon_avg):
                player_row["defcon_avg"] = min(float(current_defcon_avg), 10.5)
                player_row["defcon_avg_median"] = min(float(current_defcon_avg), 10.5)
            elif position == "MID" and pd.notna(current_defcon_avg):
                player_row["defcon_avg"] = min(float(current_defcon_avg), 12.5)
                player_row["defcon_avg_median"] = min(float(current_defcon_avg), 12.5)

        rolling_cards = 0.1
        if len(history_player) <= 6:
            overscore = 1
            overassist = 1
        elif len(history_player) <= 10:
            overscore = 1
            overassist = 1
            rolling_cards = player_row["Rolling_cards"].values[0]
        else:
            rolling_cards = player_row["Rolling_cards"].values[0]
            
            
            
        player_risiko = _risk_from_rolling_team_minutes(player_row)

        if name in Manual_Player_Risk:
            player_risiko = Manual_Player_Risk[name]

        # ✅ set weighted understat fields
        player_row["Understat_pos"] = main_pos
        player_row["Understat_POSXG"] = posxg
        player_row["Understat_POSXG_Share"] = posxg_share
        player_row["Understat_POSXA"] = posxa
        player_row["Understat_POSXA_Share"] = posxa_share
        player_row["Understat_XG"] = posxg
        player_row["Understat_Goal_Index_Share"] = posxg_share
        player_row["Understat_XA"] = posxa
        player_row["Understat_Assist_Index_Share"] = posxa_share

        player_row["Team_Pen_Data"] = player_team_pen_data
        player_row["Pen_Number"] = pen_number
        player_row["player_risiko"] = player_risiko
        player_row["Goal_Index"] = player_row["Understat_XG"] * player_risiko + (1 - player_risiko) * player_row["Goal_Statistics"]
        player_row["Assist_Index"] = player_row["Understat_XA"] * player_risiko + (1 - player_risiko) * player_row["Assist_Statistics"]
        player_row["Player_code"] = player_code
        



        for i in range(len(clusters)):
            gw_i = int(GW[i])

            player_row["Cluster"] = clusters[i]
            player_row["XGH"] = XGH[i]
            player_row["XGCH"] = XGCH[i]
            player_row["XGA"] = XGA[i]
            player_row["XGCA"] = XGCA[i]
            player_row["Own_Attacking_form"] = own_XG[i]
            player_row["XGC_DEF"] = XGC_DEF[i]
            player_row["XGC_FWD"] = XGC_FWD[i]
            player_row["XGC_MID"] = XGC_MID[i]
            player_row["was_home"] = home[i]
            player_row["GW"] = GW[i]
            player_row["played_XGC"] = played_XGC[i]
            player_row["played_XG"] = played_XG[i]
            player_row["opp_code"] = opp_code[i]
            player_row["Team"] = team_code
            player_row["Average_Overscore"] = overscore
            player_row["Average_OverAssist"] = overassist
            player_row["average_minutes"] = float(mins_lookup.loc[(name, gw_i), "average_minutes"]) if (name, gw_i) in mins_lookup.index else 1.0
            player_row["Opp_defcon"] = defcons[i]
            player_row["Opp_Saves_Against"] = saves[i]
            player_row["fix_id"] = fix_ids[i]
            player_row["fix_percentage"] = fix_percent[i]
            player_row["Big_Chances"] = big_chances
            player_row["Big_Chances_Created"] = big_chances_created
            player_row["Rolling_cards"] = rolling_cards
            player_row["Opp_Goal_Threat_Pos"] = goal_pos[i]
            player_row["Opp_Assist_Threat_Pos"] = ass_pos[i]
            player_row["Rolling_Team_Defcon"]=Team_defcon[i]

            Future_dataframe = pd.concat([Future_dataframe, player_row], axis=0, ignore_index=True)
            
            
            
    #New Players        
    if Players_without_history:
        column_dummy=[]
        for t in range(len(Players_without_history[0])):
            column_dummy.append(str(t))
        missing_players_df=pd.DataFrame(Players_without_history, columns=column_dummy)
    else:
        missing_players_df = pd.DataFrame()
    missing_players_df.to_csv("Player_without_history.csv")
    no_history_profile_source = Future_dataframe.copy()
    for player in Players_without_history:
        name=player[0]
        print(name)
        team_code=player[1]
        player_code=player[2]
        position=player[3]
        main_pos=player[4]
        minutes=player[5]
        team_id=player[6]
        pen_number=player[7]
        player_team_pen_data=player[8]
        
        
        exclude_columns = [
            "kickoff_time", "season", "position", "Team", "name", "gamepos", "GW",
            "Understat_pos", "Average_Reference_Players",
        ]
        
        player_cluster = _select_no_history_profile_cluster(
            no_history_profile_source,
            team_code,
            position,
            main_pos,
        )
        all_profile_columns = list(dict.fromkeys(list(no_history_profile_source.columns) + list(Future_dataframe.columns)))
        player_cluster = (
            player_cluster
            .reindex(columns=all_profile_columns)
            .replace([np.inf, -np.inf], 0)
            .fillna(0)
        )
        player_row = no_history_profile_source.head(1).copy().reindex(columns=all_profile_columns)
        columns_to_average = [col for col in all_profile_columns if col not in exclude_columns]
        for col in columns_to_average:
            if col not in player_cluster.columns:
                player_cluster[col] = np.nan
            if col not in player_row.columns:
                player_row[col] = np.nan
        player_row[columns_to_average] = _mean_numeric_profile(
            player_cluster,
            columns_to_average,
        ).to_numpy()
        if player_cluster.empty:
            numeric_defaults = player_row[columns_to_average].apply(pd.to_numeric, errors="coerce")
            player_row[columns_to_average] = numeric_defaults.fillna(0.0)
        else:
            player_row[columns_to_average] = (
                player_row[columns_to_average]
                .apply(pd.to_numeric, errors="coerce")
                .fillna(0.0)
            )
        
        if name in new_team_cluster:
            members = new_team_cluster[name]
            cluster_df = Future_dataframe[Future_dataframe["name"].isin(members)].reindex(columns=all_profile_columns)
            cluster_means = _mean_numeric_profile(cluster_df, columns_to_average)
            player_row[columns_to_average] = 0.5 * player_row[columns_to_average] + 0.5 * cluster_means

        
        
        # Upcomming
        clusters, home, n_matches, XGH, XGCH, XGA, XGCA, XGC_DEF, XGC_FWD, XGC_MID, own_XG, GW, played_XGC, played_XG, opp_code, defcons,saves, goal_pos, ass_pos, fix_ids, fix_percent,Team_defcon = next_opp(
            team_id, time_list, fixture_data, kmeans, team_code, current_teams, main_pos
        )
        
        playerMins = xmins[xmins["name"] == name]
        
        mins_lookup = (
            playerMins[["name", "GW", "Final_minutes_Adjusted"]]
            .rename(columns={"Final_minutes_Adjusted": "average_minutes"})
            .set_index(["name", "GW"])
        )
        
        player_row["name"] = name
        player_row["Team"] = team_code
        player_row["position"] = position
        player_row["Average_Reference_Players"] = ""
        player_row["gamepos"] = main_pos if pd.notna(main_pos) and str(main_pos).strip() else position
        player_row["Average_Overscore"] = 1
        player_row["Average_OverAssist"] = 1
        player_row["TP_std_20"] = 3
        player_row["Understat_pos"] = main_pos
        main_pos, posxg, posxg_share, posxa, posxa_share = _weighted_understat_for_player(
            name=name,
            team_code=team_code,
            understat_pos=understat_pos,
            understat_team=understat_team,
            fpl_position=position,
        )
        player_row["Team_Pen_Data"] = player_team_pen_data
        player_row["Pen_Number"] = pen_number
        player_risiko = _risk_from_rolling_team_minutes(player_row)
        if name in Manual_Player_Risk:
            player_risiko = Manual_Player_Risk[name]
        player_row["player_risiko"] = player_risiko
        player_row["Player_code"] = player_code
        player_row["Rolling_cards"] = 0.1
        def _safe_scalar(value, default=0.0):
            scalar = pd.to_numeric(pd.Series([value]), errors="coerce").iloc[0]
            return default if pd.isna(scalar) else float(scalar)

        goal_statistics = _safe_scalar(player_row.get("Goal_Statistics"))
        assist_statistics = _safe_scalar(player_row.get("Assist_Statistics"))
        defcon_avg = _safe_scalar(player_row.get("defcon_avg"))
        player_row["Understat_pos"] = main_pos
        understat_posxg = float(posxg)
        understat_posxa = float(posxa)
        understat_posxg_share = float(posxg_share)
        understat_posxa_share = float(posxa_share)
        share_of_xg = _safe_scalar(player_row.get("Share_of_XG"))
        share_of_xa = _safe_scalar(player_row.get("Share_of_XA"))
        share_of_xg_short = _safe_scalar(player_row.get("Share_of_XG_Short"))
        share_of_xa_short = _safe_scalar(player_row.get("Share_of_XA_Short"))
        rolling_threat_share = _safe_scalar(player_row.get("Rolling_adjusted_Threat_per90_share"))
        rolling_creativity_share = _safe_scalar(player_row.get("Rolling_adjusted_creativity_per90_share"))

        if share_of_xg <= 0 and understat_posxg_share > 0:
            share_of_xg = understat_posxg_share
        if share_of_xa <= 0 and understat_posxa_share > 0:
            share_of_xa = understat_posxa_share
        if share_of_xg_short <= 0 and understat_posxg_share > 0:
            share_of_xg_short = understat_posxg_share
        if share_of_xa_short <= 0 and understat_posxa_share > 0:
            share_of_xa_short = understat_posxa_share
        if goal_statistics <= 0 and understat_posxg > 0:
            goal_statistics = understat_posxg
        if assist_statistics <= 0 and understat_posxa > 0:
            assist_statistics = understat_posxa

        player_row["Goal_Statistics"] = goal_statistics
        player_row["Assist_Statistics"] = assist_statistics
        player_row["defcon_avg"] = defcon_avg
        player_row["Understat_POSXG"] = understat_posxg
        player_row["Understat_POSXA"] = understat_posxa
        player_row["Understat_POSXG_Share"] = understat_posxg_share
        player_row["Understat_POSXA_Share"] = understat_posxa_share
        player_row["Understat_XG"] = understat_posxg
        player_row["Understat_XA"] = understat_posxa
        player_row["Understat_Goal_Index_Share"] = understat_posxg_share
        player_row["Understat_Assist_Index_Share"] = understat_posxa_share
        player_row["Share_of_XG"] = share_of_xg
        player_row["Share_of_XA"] = share_of_xa
        player_row["Share_of_XG_Short"] = share_of_xg_short
        player_row["Share_of_XA_Short"] = share_of_xa_short
        player_row["Rolling_adjusted_Threat_per90_share"] = rolling_threat_share
        player_row["Rolling_adjusted_creativity_per90_share"] = rolling_creativity_share
        player_row["Goal_Index"] = understat_posxg * player_risiko + (1 - player_risiko) * goal_statistics
        player_row["Assist_Index"] = understat_posxa * player_risiko + (1 - player_risiko) * assist_statistics
        player_row["Defcon_Index"] = 0.0
        
        print(minutes)
        for i in range(len(clusters)):
            gw_i = int(GW[i])
            print(GW[i])
            player_row["Cluster"] = clusters[i]
            player_row["XGH"] = XGH[i]
            player_row["XGCH"] = XGCH[i]
            player_row["XGA"] = XGA[i]
            player_row["XGCA"] = XGCA[i]
            player_row["Own_Attacking_form"] = own_XG[i]
            player_row["XGC_DEF"] = XGC_DEF[i]
            player_row["XGC_FWD"] = XGC_FWD[i]
            player_row["XGC_MID"] = XGC_MID[i]
            player_row["was_home"] = home[i]
            player_row["GW"] = GW[i]
            player_row["played_XGC"] = played_XGC[i]
            player_row["played_XG"] = played_XG[i]
            player_row["opp_code"] = opp_code[i]
            player_row["average_minutes"] = float(mins_lookup.loc[(name, gw_i), "average_minutes"]) if (name, gw_i) in mins_lookup.index else 1.0
            
            player_row["Opp_defcon"] = defcons[i]
            player_row["Opp_Saves_Against"] = saves[i]
            player_row["fix_id"] = fix_ids[i]
            player_row["fix_percentage"] = fix_percent[i]
            player_row["Opp_Goal_Threat_Pos"] = goal_pos[i]
            player_row["Opp_Assist_Threat_Pos"] = ass_pos[i]
            player_row["Rolling_Team_Defcon"]=Team_defcon[i]

            Future_dataframe = pd.concat([Future_dataframe, player_row], axis=0, ignore_index=True)
        
        
        
    print("Ferdig")
    

    Future_dataframe.to_csv("Player_Prediction_set.csv", index=False)
    
    add_team_share_per90()
    
    df = pd.read_csv("Player_Prediction_set.csv")
    if "Average_Reference_Players" not in df.columns:
        df["Average_Reference_Players"] = ""
    else:
        df["Average_Reference_Players"] = df["Average_Reference_Players"].fillna("")
    required_zero_cols = [
        "Understat_XG",
        "Understat_XA",
        "Understat_Goal_Index_Share",
        "Understat_Assist_Index_Share",
        "Understat_POSXG",
        "Understat_POSXA",
        "Understat_POSXG_Share",
        "Understat_POSXA_Share",
        "Goal_Statistics",
        "Assist_Statistics",
        "Goal_Statistics_share",
        "Assist_Statistics_share",
        "Rolling_adjusted_XG",
        "Rolling_adjusted_XA",
        "Rolling_adjusted_Threat_per90",
        "Rolling_adjusted_creativity_per90",
        "Rolling_adjusted_Threat_per90_share",
        "Rolling_adjusted_creativity_per90_share",
        "Share_of_XG",
        "Share_of_XA",
        "Share_of_XG_Short",
        "Share_of_XA_Short",
        "xg_share_index_dec",
        "xa_share_index_dec",
        "Goal_Statistics_Index_dec",
        "Assist_Statistics_Index_dec",
        "Defcon_Statistics_Index_dec",
        "defcon_avg",
        "player_risiko",
    ]
    for col in required_zero_cols:
        if col not in df.columns:
            df[col] = 0.0
        df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0.0)

    # Reassert the risk from the final dataframe so later profile/cluster
    # blending cannot alter it. Manual per-player overrides still take priority.
    if "Rolling_Team_Minutes" not in df.columns:
        df["Rolling_Team_Minutes"] = 0.0
    rolling_team_minutes = (
        pd.to_numeric(df["Rolling_Team_Minutes"], errors="coerce")
        .fillna(0.0)
        .clip(lower=0.0)
    )
    df["player_risiko"] = 1.0 - np.minimum(0.6, rolling_team_minutes / 2000.0)
    if Manual_Player_Risk and "name" in df.columns:
        manual_risk = df["name"].map(Manual_Player_Risk)
        df.loc[manual_risk.notna(), "player_risiko"] = manual_risk[manual_risk.notna()]

    df["Goal_Index"] = df["Understat_XG"] * df["player_risiko"] + (1 - df["player_risiko"]) * (df["Goal_Statistics"]*0.25+df["Rolling__XG_per90_Index"]*0.55+df["Rolling_adjusted_XG"]*0.0+0.2*df['Goal_Statistics_Index_dec'])
    df["Assist_Index"] = df["Understat_XA"] * df["player_risiko"] + (1 - df["player_risiko"]) * (df["Assist_Statistics"]*0.25+df["Rolling__XA_per90_Index"]*0.55+df["Rolling_adjusted_XA"]*0.0+0.2*df['Assist_Statistics_Index_dec'])
    df["Goal_Index_Share"] = df["Understat_Goal_Index_Share"] * df["player_risiko"] + (1 - df["player_risiko"]) * (df["xg_share_index_dec"]*0.4+df["Share_of_XG_overall"]*0.25+df["Share_of_XG"]*0.25+0.1*df['Share_of_XG_Short']+0*df['Rolling_adjusted_Threat_per90_share'])
    df["Assist_Index_Share"] = df["Understat_Assist_Index_Share"] * df["player_risiko"] + (1 - df["player_risiko"]) * (df["xa_share_index_dec"]*0.4+df["Share_of_XA_overall"]*0.25+df["Share_of_XA"]*0.25+0.1*df['Share_of_XA_Short']+0*df['Rolling_adjusted_creativity_per90_share'])
    df["Defcon_Index"] = (
        df["defcon_avg"] * 0.3
        + 0.15 * (
            6.5 * df["defcon_avg_hit_rate_T0"]
            + 2.0 * df["defcon_avg_hit_rate_T1"]
            + 2.5 * df["defcon_avg_hit_rate_T2"]
            + 2.5 * df["defcon_avg_hit_rate_T3"]
            + 2.0 * df["defcon_avg_hit_rate"]
        )
        +0.3*df["defcon_avg_median"]
        +0.25*df["Defcon_Statistics_Index_dec"]
    )
    
    df["Rolling_adjusted_BPS_2"]=df["Rolling_adjusted_BPS_2"]*0.65+0.35*df["Rolling_adjusted_BPS_Median"]

    df["average_minutes"] = pd.to_numeric(
        df["average_minutes"],
        errors="coerce",
    ).fillna(0.0)
    df["_minutes_factor"] = (
        df["average_minutes"]
        .clip(lower=0.0)
        / 90.0
    )
    df["Goal_Weight"] = (
        pd.to_numeric(
            df["Goal_Index"],
            errors="coerce",
        ).fillna(0.0)
        * df["_minutes_factor"]
    )
    df["Assist_Weight"] = (
        pd.to_numeric(
            df["Assist_Index"],
            errors="coerce",
        ).fillna(0.0)
        * df["_minutes_factor"]
    )
    df["Defcon_Weight"] = (
        pd.to_numeric(
            df["Defcon_Index"],
            errors="coerce",
        ).fillna(0.0)
        * df["_minutes_factor"]
    )
    goal_weight_sum = df.groupby(
        ["Team", "fix_id"],
        dropna=False,
    )["Goal_Weight"].transform("sum")
    assist_weight_sum = df.groupby(
        ["Team", "fix_id"],
        dropna=False,
    )["Assist_Weight"].transform("sum")
    defcon_weight_sum = df.groupby(
        ["Team", "fix_id"],
        dropna=False,
    )["Defcon_Weight"].transform("sum")
    df["Goal_Weight_Share"] = np.where(
        goal_weight_sum > 0,
        df["Goal_Weight"] / goal_weight_sum,
        0.0,
    )*0.6+0.4*(df["Goal_Index_Share"]*df["_minutes_factor"])
    df["Assist_Weight_Share"] = np.where(
        assist_weight_sum > 0,
        df["Assist_Weight"] / assist_weight_sum,
        0.0,
    )*0.6+0.4*(df["Assist_Index_Share"]*df["_minutes_factor"])
    df["Defcon_Weight_Share"] = np.where(
        defcon_weight_sum > 0,
        df["Defcon_Weight"] / defcon_weight_sum,
        0.0,
    )
    
    df["Goal_Weight_Share_Minutes_90"] =np.where(
        goal_weight_sum > 0, (
        pd.to_numeric(
            df["Goal_Index"],
            errors="coerce",
        ).fillna(0.0)
        / goal_weight_sum
    ), 0.0)*0.6+0.4*df["Goal_Index_Share"]
    df["Assist_Weight_Share_Minutes_90"] =np.where(
        assist_weight_sum > 0, (
        pd.to_numeric(
            df["Assist_Index"],
            errors="coerce",
        ).fillna(0.0)
        / assist_weight_sum
    ), 0.0)*0.6+0.4*df["Assist_Index_Share"]
    df["Defcon_Weight_Share_Minutes_90"] =np.where(
        defcon_weight_sum > 0, (
        pd.to_numeric(
            df["Defcon_Index"],
            errors="coerce",
        ).fillna(0.0)
        / defcon_weight_sum
    ), 0.0)
    df = df.drop(columns=["_minutes_factor"])

               
    df.to_csv("Player_Prediction_set.csv", index=False)
    
    
    missing_names = [n for n in names if n not in Future_dataframe["name"].values]
    print("Missing players:", missing_names)
    print("Total missing:", len(missing_names))

if __name__ == "__main__":
    GeneratePlayerData(2, "Raw_Data_25\Fantasy_season_2025_Fixtures.csv","Raw_Data_25/current_players.csv","Raw_Data_24\current_teams.csv")
