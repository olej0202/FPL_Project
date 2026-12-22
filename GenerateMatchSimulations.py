"""
GenerateMatchSimulations.py

Detailed match-engine simulator using the same data dependencies and core profiles as
GenerateSimulater.py, but with explicit attacking turns and possession events.

Rules implemented:
- Teams get attacking turns based on offensive strength (default around 10, bounded 6..18).
- Each attack selects a creator from minutes-adjusted assist-share pool.
- Opposition can stop attack on pass (defensive-strength-dependent).
- If pass succeeds, a shooter is selected from minutes-adjusted goal-share pool.
- Opposition can block the shot (same stop probability as pass phase).
- If not blocked, scoring probability is applied (capped at 50%).

Outputs:
- SImulator/match_outcomes_score_predictions_detailed.csv
- SImulator/player_outcomes_per_gw_detailed.csv
- SImulator/sample_detailed_match.txt
"""

from __future__ import annotations

import argparse
import math
import random
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import GenerateSimulater as base


# -----------------------------
# Detailed engine parameters
# -----------------------------
BASE_DIR = Path(__file__).resolve().parent

FIXTURE_PATH = base.FIXTURE_PATH
CURRENT_TEAMS_PATH = base.CURRENT_TEAMS_PATH
CURRENT_PLAYERS_PATH = base.CURRENT_PLAYERS_PATH
TEAM_HISTORY_PATH = base.TEAM_HISTORY_PATH
PLAYER_PREDICTION_PATH = base.PLAYER_PREDICTION_PATH
PLAYER_HISTORY_PATH = base.PLAYER_HISTORY_PATH

OUTPUT_DIR = base.OUTPUT_DIR
DETAILED_MATCH_OUTPUT_PATH = OUTPUT_DIR / "match_outcomes_score_predictions_detailed.csv"
DETAILED_PLAYER_OUTPUT_PATH = OUTPUT_DIR / "player_outcomes_per_gw_detailed.csv"
SAMPLE_MATCH_PATH = OUTPUT_DIR / "sample_detailed_match.txt"

SIMULATIONS_PER_MATCH = 5000
RANDOM_SEED = 42
SIMULATE_ALL_FUTURE_GWS = True
HORIZON_GWS: Optional[int] = None

# attack-turn model
ATTACK_TURNS_BASE = 10.0
ATTACK_TURNS_MIN = 6
ATTACK_TURNS_MAX = 18
ATTACK_STRENGTH_EXP = 1.06
ATTACK_HOME_SHIFT = 0.40
ATTACKS_NOISE_STD = 1.15

# defensive stop model (best ~50%, worst ~20%)
DEF_STOP_BASE = 0.33
DEF_STOP_SCALE = 0.24
DEF_STOP_MIN = 0.20
DEF_STOP_MAX = 0.50

# scoring model (rule cap at 50%)
GOAL_PROB_GLOBAL_SCALE = 1.00
GOAL_PROB_MIN = 0.06
GOAL_PROB_MAX = 0.50
GOAL_FINISH_SHARE_BOOST = 0.32

# attack-level shocks
TEMPO_SHOCK_STD = 0.08


def clamp_int(x: int, lo: int, hi: int) -> int:
    return int(max(lo, min(hi, x)))


def offensive_turn_mean(team_profile: Dict, opp_profile: Dict, league: Dict, is_home: bool) -> float:
    """Team attacks formula: maps team attacking strength/context to mean attacking turns (6..18)."""
    if is_home:
        ratio = base.safe_div(team_profile.get("attack_home", league["home_xg"]), max(0.25, league["home_xg"]), 1.0)
    else:
        ratio = base.safe_div(team_profile.get("attack_away", league["away_xg"]), max(0.25, league["away_xg"]), 1.0)

    form_attack = base.clamp(float(team_profile.get("form_attack_ratio", 1.0)), 0.70, 1.35)
    style = base.clamp(float(team_profile.get("attack_style_ratio", 1.0)), 0.80, 1.30)
    trend = base.clamp(1.0 + 0.12 * float(team_profile.get("xg_slope", 0.0)), 0.88, 1.12)
    own_elo = float(team_profile.get("elo", 1000.0))
    opp_elo = float(opp_profile.get("elo", 1000.0))
    elo_mult = base.clamp(math.exp((own_elo - opp_elo) / 2800.0), 0.92, 1.10)
    opp_vuln = base.clamp(float(opp_profile.get("defence_vulnerability_ratio", 1.0)), 0.78, 1.30)

    strength = math.exp(
        0.50 * math.log(max(0.35, ratio))
        + 0.20 * math.log(max(0.55, form_attack))
        + 0.16 * math.log(max(0.60, style))
        + 0.14 * math.log(max(0.60, opp_vuln))
    )
    strength *= trend * elo_mult

    turns = ATTACK_TURNS_BASE * (base.clamp(strength, 0.55, 1.75) ** ATTACK_STRENGTH_EXP)
    if is_home:
        turns += ATTACK_HOME_SHIFT
    return base.clamp(turns, float(ATTACK_TURNS_MIN), float(ATTACK_TURNS_MAX))


def defensive_stop_prob(def_team_profile: Dict, opp_att_profile: Dict, league: Dict, is_home_defending: bool) -> float:
    """Team defence formula: probability to stop an attack at pass/shot-block stage (20%..50%)."""
    if is_home_defending:
        def_val = max(0.20, float(def_team_profile.get("defence_home", league["home_xgc"])))
        lg = max(0.20, float(league["home_xgc"]))
        opp_att = base.safe_div(float(opp_att_profile.get("attack_away", league["away_xg"])), max(0.25, league["away_xg"]), 1.0)
    else:
        def_val = max(0.20, float(def_team_profile.get("defence_away", league["away_xgc"])))
        lg = max(0.20, float(league["away_xgc"]))
        opp_att = base.safe_div(float(opp_att_profile.get("attack_home", league["home_xg"])), max(0.25, league["home_xg"]), 1.0)

    def_quality = base.safe_div(lg, def_val, 1.0)
    form_def = base.safe_div(1.0, base.clamp(float(def_team_profile.get("form_defence_ratio", 1.0)), 0.70, 1.35), 1.0)
    vuln = base.safe_div(1.0, base.clamp(float(def_team_profile.get("defence_vulnerability_ratio", 1.0)), 0.78, 1.30), 1.0)
    own_elo = float(def_team_profile.get("elo", 1000.0))
    opp_elo = float(opp_att_profile.get("elo", 1000.0))
    elo_mult = base.clamp(math.exp((own_elo - opp_elo) / 2800.0), 0.92, 1.10)

    quality = math.exp(
        0.52 * math.log(max(0.45, def_quality))
        + 0.20 * math.log(max(0.55, form_def))
    )
    quality *= elo_mult

    p = DEF_STOP_BASE + DEF_STOP_SCALE * (quality - 1.0)
    return base.clamp(p, DEF_STOP_MIN, DEF_STOP_MAX)


def capped_overscore(row_or_player: Dict) -> float:
    return base.clamp(float(row_or_player.get("average_overscore_cap", row_or_player.get("Average_Overscore", 1.0))), 0.9, 1.15)


def player_weight_share(weights: List[float], idx: Optional[int]) -> float:
    if idx is None or idx < 0 or idx >= len(weights):
        return 0.0
    s = sum(max(0.0, w) for w in weights)
    if s <= 0:
        return 0.0
    return max(0.0, weights[idx]) / s


def weighted_team_finish_prob(players: List[Dict], goal_weights: List[float]) -> float:
    """Player goal pool formula: weighted average of capped(Average_Overscore)/2 across shooter pool."""
    total = sum(max(0.0, w) for w in goal_weights)
    if total <= 0 or not players:
        return 0.50
    p = 0.0
    for i, pl in enumerate(players):
        share = max(0.0, goal_weights[i]) / total
        p += share * (capped_overscore(pl) / 2.0)
    return base.clamp(p, 0.40, 0.58)


def team_goal_scale(
    target_lambda: float,
    n_attacks: int,
    stop_prob: float,
    avg_finish_prob: float,
) -> float:
    """Scale factor to align detailed attack engine with target team lambda for that simulation draw."""
    denom = max(0.20, n_attacks * (1.0 - stop_prob) * (1.0 - stop_prob) * avg_finish_prob)
    scale = GOAL_PROB_GLOBAL_SCALE * target_lambda / denom
    return base.clamp(scale, 0.35, 2.30)


def shot_goal_probability(shooter: Dict, shooter_share: float, goal_scale_team: float) -> float:
    """Player goal formula per unblocked shot."""
    shooter_goal_prob = capped_overscore(shooter) / 2.0
    finish_mult = base.clamp(0.82 + GOAL_FINISH_SHARE_BOOST * math.sqrt(max(0.0, shooter_share)), 0.72, 1.34)
    return base.clamp(shooter_goal_prob * goal_scale_team * finish_mult, GOAL_PROB_MIN, GOAL_PROB_MAX)


def build_fixture_player_overscore_map(
    player_projection_rows: List[Dict],
    fixtures: List[Dict],
) -> Dict[int, Dict[int, Dict[str, float]]]:
    fixture_codes = {fx["fixture_code"] for fx in fixtures}
    fixture_idx = {}
    for fx in fixtures:
        fixture_idx[(fx["GW"], fx["home_team_code"], fx["away_team_code"])] = fx["fixture_code"]
        fixture_idx[(fx["GW"], fx["away_team_code"], fx["home_team_code"])] = fx["fixture_code"]

    agg_sum: Dict[Tuple[int, int, str], float] = {}
    agg_w: Dict[Tuple[int, int, str], float] = {}

    for row in player_projection_rows:
        gw = base.parse_int(row.get("GW"))
        team_code = base.parse_int(row.get("Team"), default=base.parse_int(row.get("team_code")))
        opp_code = base.parse_int(
            row.get("opp_code"),
            default=base.parse_int(row.get("opponent_code"), default=base.parse_int(row.get("opponent_team"))),
        )
        fixture_code = base.parse_int(row.get("fix_id"), default=base.parse_int(row.get("fixture")))
        if fixture_code not in fixture_codes and gw is not None and team_code is not None and opp_code is not None:
            fixture_code = fixture_idx.get((gw, team_code, opp_code))
        if fixture_code not in fixture_codes or team_code is None:
            continue

        name = str(row.get("name", "")).strip()
        if not name or name == "0":
            continue

        ov = base.clamp(base.first_float(row, ["Average_Overscore"], 1.0), 0.9, 1.15)
        mins = base.clamp(base.first_float(row, ["average_minutes", "Avg_Minutes", "minutes"], 0.0), 0.0, 120.0)
        w = max(0.05, base.pool_minutes_share(mins))
        nkey = base.normalize_player_name(name)
        key = (int(fixture_code), int(team_code), nkey)

        agg_sum[key] = agg_sum.get(key, 0.0) + ov * w
        agg_w[key] = agg_w.get(key, 0.0) + w

    out: Dict[int, Dict[int, Dict[str, float]]] = {}
    for (fxc, team_code, nkey), s in agg_sum.items():
        ww = max(1e-9, agg_w.get((fxc, team_code, nkey), 0.0))
        out.setdefault(fxc, {}).setdefault(team_code, {})[nkey] = base.clamp(s / ww, 0.9, 1.15)
    return out


def attach_overscore_to_player_profiles(
    pools: Dict[int, Dict[int, List[Dict]]],
    overscore_map: Dict[int, Dict[int, Dict[str, float]]],
) -> None:
    for fixture_code, team_map in pools.items():
        fx_map = overscore_map.get(fixture_code, {})
        for team_code, players in team_map.items():
            tmap = fx_map.get(team_code, {})
            for p in players:
                nkey = base.normalize_player_name(str(p.get("name", "")))
                p["average_overscore_cap"] = base.clamp(tmap.get(nkey, 1.0), 0.9, 1.15)


def draw_attack_turns(mean_attacks: float, tempo_mult: float, rng: random.Random) -> int:
    noisy_mean = base.clamp(mean_attacks * tempo_mult + rng.gauss(0.0, ATTACKS_NOISE_STD), 4.0, 24.0)
    attacks = base.poisson_sample(noisy_mean, rng)
    return clamp_int(attacks, ATTACK_TURNS_MIN, ATTACK_TURNS_MAX)


def simulate_fixture_detailed(
    fixture: Dict,
    home_profile: Dict,
    away_profile: Dict,
    league: Dict,
    players_by_team: Dict[int, List[Dict]],
    team_assist_ratio: Dict[int, float],
    simulations: int,
    rng: random.Random,
    capture_first_match_log: bool = False,
) -> Tuple[Dict, List[Dict], List[str]]:
    home_code = fixture["home_team_code"]
    away_code = fixture["away_team_code"]
    home_players = players_by_team.get(home_code, [])
    away_players = players_by_team.get(away_code, [])

    lambda_home, lambda_away = base.estimate_match_lambdas(home_profile, away_profile, league)

    # Attack-turn controls derived from strengths and target lambdas
    mean_home_attacks = offensive_turn_mean(home_profile, away_profile, league, is_home=True)
    mean_away_attacks = offensive_turn_mean(away_profile, home_profile, league, is_home=False)
    stop_home_attack = defensive_stop_prob(away_profile, home_profile, league, is_home_defending=False)
    stop_away_attack = defensive_stop_prob(home_profile, away_profile, league, is_home_defending=True)

    home_assist_prob = team_assist_ratio.get(home_code, base.DEFAULT_ASSIST_RATIO)
    away_assist_prob = team_assist_ratio.get(away_code, base.DEFAULT_ASSIST_RATIO)

    home_pool_equiv = base.player_pool_equivalent(home_players)
    away_pool_equiv = base.player_pool_equivalent(away_players)

    home_goal_top_n = base.dynamic_top_n_from_pool(
        home_pool_equiv, base.GOAL_ALLOCATION_TOP_FRAC, base.GOAL_ALLOCATION_MIN_TOP_N, base.GOAL_ALLOCATION_TOP_N
    )
    away_goal_top_n = base.dynamic_top_n_from_pool(
        away_pool_equiv, base.GOAL_ALLOCATION_TOP_FRAC, base.GOAL_ALLOCATION_MIN_TOP_N, base.GOAL_ALLOCATION_TOP_N
    )
    home_assist_top_n = base.dynamic_top_n_from_pool(
        home_pool_equiv, base.ASSIST_ALLOCATION_TOP_FRAC, base.ASSIST_ALLOCATION_MIN_TOP_N, base.ASSIST_ALLOCATION_TOP_N
    )
    away_assist_top_n = base.dynamic_top_n_from_pool(
        away_pool_equiv, base.ASSIST_ALLOCATION_TOP_FRAC, base.ASSIST_ALLOCATION_MIN_TOP_N, base.ASSIST_ALLOCATION_TOP_N
    )

    scoreline_counts: Dict[str, int] = {}
    home_wins = draws = away_wins = 0
    btts = over25 = home_cs = away_cs = 0
    home_goals_sum = away_goals_sum = 0

    # detailed aggregates
    home_attacks_sum = away_attacks_sum = 0
    home_pass_ok_sum = away_pass_ok_sum = 0
    home_shots_sum = away_shots_sum = 0
    home_blocked_sum = away_blocked_sum = 0
    home_turnovers_sum = away_turnovers_sum = 0

    goal_total = {}
    assist_total = {}
    goal_any = {}
    assist_any = {}
    shot_total = {}
    keypass_total = {}
    first_match_log: List[str] = []

    for _iter in range(simulations):
        home_goal_weights, home_assist_weights, home_attack_mult = base.sample_shocked_player_weights(home_players, rng)
        away_goal_weights, away_assist_weights, away_attack_mult = base.sample_shocked_player_weights(away_players, rng)
        home_goal_weights = base.sparsify_weights(home_goal_weights, home_goal_top_n, base.ALLOCATION_TAIL_SCALE)
        away_goal_weights = base.sparsify_weights(away_goal_weights, away_goal_top_n, base.ALLOCATION_TAIL_SCALE)
        home_assist_weights = base.sparsify_weights(home_assist_weights, home_assist_top_n, base.ALLOCATION_TAIL_SCALE)
        away_assist_weights = base.sparsify_weights(away_assist_weights, away_assist_top_n, base.ALLOCATION_TAIL_SCALE)
        home_assist_weights = base.cap_weight_shares(home_assist_weights, base.MAX_ASSIST_WEIGHT_SHARE)
        away_assist_weights = base.cap_weight_shares(away_assist_weights, base.MAX_ASSIST_WEIGHT_SHARE)

        tempo_mult = base.clamp(math.exp(rng.gauss(0.0, TEMPO_SHOCK_STD)), 0.82, 1.24)
        home_sigma = base.clamp(home_profile.get("attack_shock_std_home", base.TEAM_SHOCK_STD_BASE), base.TEAM_SHOCK_STD_MIN, base.TEAM_SHOCK_STD_MAX)
        away_sigma = base.clamp(away_profile.get("attack_shock_std_away", base.TEAM_SHOCK_STD_BASE), base.TEAM_SHOCK_STD_MIN, base.TEAM_SHOCK_STD_MAX)
        home_team_mult = base.clamp(math.exp(rng.gauss(-0.5 * home_sigma * home_sigma, home_sigma)), 0.62, 1.58)
        away_team_mult = base.clamp(math.exp(rng.gauss(-0.5 * away_sigma * away_sigma, away_sigma)), 0.62, 1.58)

        n_home_attacks = draw_attack_turns(mean_home_attacks, tempo_mult, rng)
        n_away_attacks = draw_attack_turns(mean_away_attacks, tempo_mult, rng)

        home_finish_avg = weighted_team_finish_prob(home_players, home_goal_weights)
        away_finish_avg = weighted_team_finish_prob(away_players, away_goal_weights)
        goal_scale_home = team_goal_scale(
            target_lambda=lambda_home * home_attack_mult * home_team_mult * tempo_mult,
            n_attacks=n_home_attacks,
            stop_prob=stop_home_attack,
            avg_finish_prob=home_finish_avg,
        )
        goal_scale_away = team_goal_scale(
            target_lambda=lambda_away * away_attack_mult * away_team_mult * tempo_mult,
            n_attacks=n_away_attacks,
            stop_prob=stop_away_attack,
            avg_finish_prob=away_finish_avg,
        )

        sequence = ["H"] * n_home_attacks + ["A"] * n_away_attacks
        rng.shuffle(sequence)

        hg = 0
        ag = 0
        h_att = a_att = 0
        h_pass_ok = a_pass_ok = 0
        h_shots = a_shots = 0
        h_blocked = a_blocked = 0
        h_turnovers = a_turnovers = 0
        iter_goal_scorers = set()
        iter_assisters = set()

        log_lines: List[str] = []
        if capture_first_match_log and _iter == 0:
            log_lines.append(
                f"Fixture {fixture['GW']} | {fixture['home_team']} vs {fixture['away_team']} | "
                f"target_lambda=({lambda_home:.3f},{lambda_away:.3f})"
            )
            log_lines.append(
                f"attack_turns(mean)=({mean_home_attacks:.2f},{mean_away_attacks:.2f}) "
                f"stop_prob=({stop_home_attack:.3f},{stop_away_attack:.3f}) "
                f"goal_scale=({goal_scale_home:.3f},{goal_scale_away:.3f})"
            )

        for i, side in enumerate(sequence, start=1):
            if side == "H":
                players = home_players
                g_weights = home_goal_weights
                a_weights = home_assist_weights
                pass_stop = stop_home_attack
                goal_scale_team = goal_scale_home
                assist_prob_team = home_assist_prob
                h_att += 1
                team_name = fixture["home_team"]
            else:
                players = away_players
                g_weights = away_goal_weights
                a_weights = away_assist_weights
                pass_stop = stop_away_attack
                goal_scale_team = goal_scale_away
                assist_prob_team = away_assist_prob
                a_att += 1
                team_name = fixture["away_team"]

            if not players:
                if capture_first_match_log and _iter == 0:
                    log_lines.append(f"{i:02d}. {team_name} attack -> no available players")
                continue

            creator_idx = base.weighted_choice_index(a_weights, rng)
            if creator_idx is None:
                if capture_first_match_log and _iter == 0:
                    log_lines.append(f"{i:02d}. {team_name} attack -> no creator selected")
                continue
            creator = players[creator_idx]
            ckey = creator["player_key"]
            keypass_total[ckey] = keypass_total.get(ckey, 0.0) + 1.0

            if rng.random() < pass_stop:
                if side == "H":
                    h_turnovers += 1
                else:
                    a_turnovers += 1
                if capture_first_match_log and _iter == 0:
                    log_lines.append(f"{i:02d}. {team_name} attack | creator={creator['name']} -> pass intercepted")
                continue

            if side == "H":
                h_pass_ok += 1
            else:
                a_pass_ok += 1

            shooter_idx = base.weighted_choice_index(g_weights, rng)
            if shooter_idx is None:
                if capture_first_match_log and _iter == 0:
                    log_lines.append(f"{i:02d}. {team_name} attack | creator={creator['name']} -> no shooter")
                continue
            shooter = players[shooter_idx]
            skey = shooter["player_key"]
            shot_total[skey] = shot_total.get(skey, 0.0) + 1.0

            if side == "H":
                h_shots += 1
            else:
                a_shots += 1

            if rng.random() < pass_stop:
                if side == "H":
                    h_blocked += 1
                else:
                    a_blocked += 1
                if capture_first_match_log and _iter == 0:
                    log_lines.append(
                        f"{i:02d}. {team_name} attack | creator={creator['name']} -> shooter={shooter['name']} | blocked"
                    )
                continue

            shooter_share = player_weight_share(g_weights, shooter_idx)
            p_goal = shot_goal_probability(shooter, shooter_share, goal_scale_team)

            if rng.random() < p_goal:
                if side == "H":
                    hg += 1
                else:
                    ag += 1
                goal_total[skey] = goal_total.get(skey, 0.0) + 1.0
                iter_goal_scorers.add(skey)

                assist_given = False
                if creator_idx != shooter_idx and rng.random() < assist_prob_team:
                    akey = creator["player_key"]
                    assist_total[akey] = assist_total.get(akey, 0.0) + 1.0
                    iter_assisters.add(akey)
                    assist_given = True
                if capture_first_match_log and _iter == 0:
                    ass_txt = f" assist={creator['name']}" if assist_given else " unassisted"
                    log_lines.append(
                        f"{i:02d}. {team_name} attack | creator={creator['name']} -> shooter={shooter['name']} | GOAL{ass_txt}"
                    )
            else:
                if capture_first_match_log and _iter == 0:
                    log_lines.append(
                        f"{i:02d}. {team_name} attack | creator={creator['name']} -> shooter={shooter['name']} | missed"
                    )

        home_goals_sum += hg
        away_goals_sum += ag
        home_attacks_sum += h_att
        away_attacks_sum += a_att
        home_pass_ok_sum += h_pass_ok
        away_pass_ok_sum += a_pass_ok
        home_shots_sum += h_shots
        away_shots_sum += a_shots
        home_blocked_sum += h_blocked
        away_blocked_sum += a_blocked
        home_turnovers_sum += h_turnovers
        away_turnovers_sum += a_turnovers

        key = f"{hg}-{ag}"
        scoreline_counts[key] = scoreline_counts.get(key, 0) + 1

        if hg > ag:
            home_wins += 1
        elif hg == ag:
            draws += 1
        else:
            away_wins += 1
        if hg + ag >= 3:
            over25 += 1
        if hg > 0 and ag > 0:
            btts += 1
        if ag == 0:
            home_cs += 1
        if hg == 0:
            away_cs += 1

        for k in iter_goal_scorers:
            goal_any[k] = goal_any.get(k, 0) + 1
        for k in iter_assisters:
            assist_any[k] = assist_any.get(k, 0) + 1

        if capture_first_match_log and _iter == 0:
            log_lines.append(
                f"Final score: {fixture['home_team']} {hg}-{ag} {fixture['away_team']} "
                f"(attacks {h_att}-{a_att}, shots {h_shots}-{a_shots}, blocked {h_blocked}-{a_blocked})"
            )
            first_match_log = log_lines

    top_scoreline, top_count = ("0-0", 0)
    if scoreline_counts:
        top_scoreline, top_count = max(scoreline_counts.items(), key=lambda x: x[1])

    avg_h = home_goals_sum / max(1, simulations)
    avg_a = away_goals_sum / max(1, simulations)

    raw_home_cs_pct = 100.0 * home_cs / max(1, simulations)
    raw_away_cs_pct = 100.0 * away_cs / max(1, simulations)
    cal_home_cs_pct = base.adjust_clean_sheet_pct_for_team(raw_home_cs_pct, home_profile, away_profile, league, is_home=True)
    cal_away_cs_pct = base.adjust_clean_sheet_pct_for_team(raw_away_cs_pct, away_profile, home_profile, league, is_home=False)

    match_row = {
        "fixture_code": fixture["fixture_code"],
        "GW": fixture["GW"],
        "home_team": fixture["home_team"],
        "away_team": fixture["away_team"],
        "home_lambda": round(lambda_home, 4),
        "away_lambda": round(lambda_away, 4),
        "home_win_pct": round(100.0 * home_wins / max(1, simulations), 3),
        "draw_pct": round(100.0 * draws / max(1, simulations), 3),
        "away_win_pct": round(100.0 * away_wins / max(1, simulations), 3),
        "home_clean_sheet_pct": round(cal_home_cs_pct, 3),
        "away_clean_sheet_pct": round(cal_away_cs_pct, 3),
        "home_clean_sheet_raw_pct": round(raw_home_cs_pct, 3),
        "away_clean_sheet_raw_pct": round(raw_away_cs_pct, 3),
        "btts_pct": round(100.0 * btts / max(1, simulations), 3),
        "over_2_5_pct": round(100.0 * over25 / max(1, simulations), 3),
        "avg_home_goals": round(avg_h, 4),
        "avg_away_goals": round(avg_a, 4),
        "home_pool_equivalent": round(home_pool_equiv, 3),
        "away_pool_equivalent": round(away_pool_equiv, 3),
        "predicted_result": f"{round(avg_h)}-{round(avg_a)}",
        "most_likely_scoreline": top_scoreline,
        "most_likely_scoreline_pct": round(100.0 * top_count / max(1, simulations), 3),
        "avg_home_attacks": round(home_attacks_sum / max(1, simulations), 3),
        "avg_away_attacks": round(away_attacks_sum / max(1, simulations), 3),
        "avg_home_passes_reached": round(home_pass_ok_sum / max(1, simulations), 3),
        "avg_away_passes_reached": round(away_pass_ok_sum / max(1, simulations), 3),
        "avg_home_shots": round(home_shots_sum / max(1, simulations), 3),
        "avg_away_shots": round(away_shots_sum / max(1, simulations), 3),
        "avg_home_blocked": round(home_blocked_sum / max(1, simulations), 3),
        "avg_away_blocked": round(away_blocked_sum / max(1, simulations), 3),
        "avg_home_turnovers": round(home_turnovers_sum / max(1, simulations), 3),
        "avg_away_turnovers": round(away_turnovers_sum / max(1, simulations), 3),
        "simulations": simulations,
    }

    player_rows: List[Dict] = []
    for side_players, team_name, opp_name, is_home in [
        (home_players, fixture["home_team"], fixture["away_team"], 1),
        (away_players, fixture["away_team"], fixture["home_team"], 0),
    ]:
        goal_weight_sum = max(1e-9, sum(p.get("goal_weight", 0.0) for p in side_players))
        assist_weight_sum = max(1e-9, sum(p.get("assist_weight", 0.0) for p in side_players))
        for p in side_players:
            k = p["player_key"]
            player_rows.append(
                {
                    "fixture_code": fixture["fixture_code"],
                    "GW": fixture["GW"],
                    "team": team_name,
                    "opponent": opp_name,
                    "was_home": is_home,
                    "player_name": p["name"],
                    "player_key": k,
                    "position": p["position"],
                    "start_probability": round(p["start_probability"], 4),
                    "expected_minutes": round(p["expected_minutes"], 2),
                    "expected_goals": round(goal_total.get(k, 0.0) / max(1, simulations), 5),
                    "anytime_goal_pct": round(100.0 * goal_any.get(k, 0) / max(1, simulations), 3),
                    "expected_assists": round(assist_total.get(k, 0.0) / max(1, simulations), 5),
                    "anytime_assist_pct": round(100.0 * assist_any.get(k, 0) / max(1, simulations), 3),
                    "expected_shots": round(shot_total.get(k, 0.0) / max(1, simulations), 5),
                    "expected_key_passes": round(keypass_total.get(k, 0.0) / max(1, simulations), 5),
                    "average_overscore_cap": round(capped_overscore(p), 4),
                    "goal_weight": round(p["goal_weight"], 6),
                    "assist_weight": round(p["assist_weight"], 6),
                    "goal_weight_share_pct": round(100.0 * p.get("goal_weight", 0.0) / goal_weight_sum, 3),
                    "assist_weight_share_pct": round(100.0 * p.get("assist_weight", 0.0) / assist_weight_sum, 3),
                    "goal_contribution_index": round(p.get("goal_contribution_index", 0.0), 5),
                    "assist_contribution_index": round(p.get("assist_contribution_index", 0.0), 5),
                    "goal_stats_current_score": round(p.get("goal_stats_current", 0.0), 5),
                    "assist_stats_current_score": round(p.get("assist_stats_current", 0.0), 5),
                    "goal_stats_historical_score": round(p.get("goal_stats_historical", 0.0), 5),
                    "assist_stats_historical_score": round(p.get("assist_stats_historical", 0.0), 5),
                    "history_reliability": round(p.get("history_reliability", 0.0), 5),
                    "minutes_volatility": round(p.get("minutes_volatility", 0.0), 5),
                    "goal_volatility": round(p.get("goal_volatility", 0.0), 5),
                    "assist_volatility": round(p.get("assist_volatility", 0.0), 5),
                    "team_pool_equivalent": round(base.player_pool_equivalent(side_players), 3),
                    "goal_allocation_top_n": home_goal_top_n if is_home else away_goal_top_n,
                    "assist_allocation_top_n": home_assist_top_n if is_home else away_assist_top_n,
                    "simulations": simulations,
                }
            )

    return match_row, player_rows, first_match_log


def run_detailed_simulator(
    fixture_path: Path,
    current_teams_path: Path,
    current_players_path: Path,
    team_history_path: Path,
    player_prediction_path: Path,
    player_history_path: Path,
    output_match_path: Path,
    output_player_path: Path,
    sample_match_path: Path,
    simulations: int,
    seed: int,
    horizon_gws: Optional[int],
) -> Tuple[List[Dict], List[Dict], List[str]]:
    team_by_id, team_by_code, _ = base.load_current_teams(current_teams_path)
    current_players_chance = base.load_current_player_availability(current_players_path)

    fixtures = base.load_upcoming_fixtures(fixture_path, team_by_id, horizon_gws)
    if not fixtures:
        raise RuntimeError("No unfinished fixtures found for simulation.")

    team_history_rows = base.read_csv_rows(team_history_path)
    player_prediction_rows = base.read_csv_rows(player_prediction_path)
    player_history_rows = base.read_csv_rows(player_history_path)

    team_profiles, league = base.build_team_profiles(team_history_rows, team_by_code)
    base.attach_team_shock_stds_from_history(
        team_history_rows=team_history_rows,
        team_profiles=team_profiles,
        league=league,
        allowed_team_codes=set(team_by_code.keys()),
    )
    ability_by_code, ability_by_name, feature_encoder = base.build_historical_player_ability(player_history_rows)
    player_profiles_by_fixture, team_assist_ratio_by_fixture = base.build_player_profiles_for_fixtures(
        player_prediction_rows,
        current_players_chance,
        fixtures=fixtures,
        ability_by_code=ability_by_code,
        ability_by_name=ability_by_name,
        feature_encoder=feature_encoder,
    )
    overscore_map = build_fixture_player_overscore_map(player_prediction_rows, fixtures)
    attach_overscore_to_player_profiles(player_profiles_by_fixture, overscore_map)

    rng = random.Random(seed)
    match_rows: List[Dict] = []
    player_rows: List[Dict] = []
    sample_log: List[str] = []

    for i, fx in enumerate(fixtures):
        home_code = fx["home_team_code"]
        away_code = fx["away_team_code"]
        home_profile = team_profiles.get(home_code)
        away_profile = team_profiles.get(away_code)
        if home_profile is None or away_profile is None:
            continue

        players_for_fixture = player_profiles_by_fixture.get(fx["fixture_code"], {})
        assist_for_fixture = team_assist_ratio_by_fixture.get(fx["fixture_code"], {})

        mrow, prows, log_lines = simulate_fixture_detailed(
            fixture=fx,
            home_profile=home_profile,
            away_profile=away_profile,
            league=league,
            players_by_team=players_for_fixture,
            team_assist_ratio=assist_for_fixture,
            simulations=simulations,
            rng=rng,
            capture_first_match_log=(i == 0),
        )
        match_rows.append(mrow)
        player_rows.extend(prows)
        if i == 0:
            sample_log = log_lines

    match_fields = [
        "fixture_code",
        "GW",
        "home_team",
        "away_team",
        "home_lambda",
        "away_lambda",
        "home_win_pct",
        "draw_pct",
        "away_win_pct",
        "home_clean_sheet_pct",
        "away_clean_sheet_pct",
        "home_clean_sheet_raw_pct",
        "away_clean_sheet_raw_pct",
        "btts_pct",
        "over_2_5_pct",
        "avg_home_goals",
        "avg_away_goals",
        "home_pool_equivalent",
        "away_pool_equivalent",
        "predicted_result",
        "most_likely_scoreline",
        "most_likely_scoreline_pct",
        "avg_home_attacks",
        "avg_away_attacks",
        "avg_home_passes_reached",
        "avg_away_passes_reached",
        "avg_home_shots",
        "avg_away_shots",
        "avg_home_blocked",
        "avg_away_blocked",
        "avg_home_turnovers",
        "avg_away_turnovers",
        "simulations",
    ]
    player_fields = [
        "fixture_code",
        "GW",
        "team",
        "opponent",
        "was_home",
        "player_name",
        "player_key",
        "position",
        "start_probability",
        "expected_minutes",
        "expected_goals",
        "anytime_goal_pct",
        "expected_assists",
        "anytime_assist_pct",
        "expected_shots",
        "expected_key_passes",
        "average_overscore_cap",
        "goal_weight",
        "assist_weight",
        "goal_weight_share_pct",
        "assist_weight_share_pct",
        "goal_contribution_index",
        "assist_contribution_index",
        "goal_stats_current_score",
        "assist_stats_current_score",
        "goal_stats_historical_score",
        "assist_stats_historical_score",
        "history_reliability",
        "minutes_volatility",
        "goal_volatility",
        "assist_volatility",
        "team_pool_equivalent",
        "goal_allocation_top_n",
        "assist_allocation_top_n",
        "simulations",
    ]

    base.write_csv(output_match_path, match_rows, match_fields)
    base.write_csv(output_player_path, player_rows, player_fields)
    sample_match_path.parent.mkdir(parents=True, exist_ok=True)
    if sample_log:
        sample_match_path.write_text("\n".join(sample_log), encoding="utf-8")

    return match_rows, player_rows, sample_log


def build_cli() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Detailed attacking-turn match simulator.")
    p.add_argument("--fixture-path", type=Path, default=FIXTURE_PATH)
    p.add_argument("--current-teams-path", type=Path, default=CURRENT_TEAMS_PATH)
    p.add_argument("--current-players-path", type=Path, default=CURRENT_PLAYERS_PATH)
    p.add_argument("--team-history-path", type=Path, default=TEAM_HISTORY_PATH)
    p.add_argument("--player-prediction-path", dest="player_prediction_path", type=Path, default=PLAYER_PREDICTION_PATH)
    p.add_argument("--player-history-path", dest="player_history_path", type=Path, default=PLAYER_HISTORY_PATH)
    p.add_argument("--output-dir", type=Path, default=OUTPUT_DIR)
    p.add_argument("--simulations", type=int, default=SIMULATIONS_PER_MATCH)
    p.add_argument("--seed", type=int, default=RANDOM_SEED)
    p.add_argument("--horizon-gws", type=int, default=HORIZON_GWS)
    return p


def main() -> None:
    try:
        sys.stdout.reconfigure(errors="replace")
    except Exception:
        pass

    args = build_cli().parse_args()
    output_dir: Path = args.output_dir
    output_dir.mkdir(parents=True, exist_ok=True)

    output_match_path = output_dir / DETAILED_MATCH_OUTPUT_PATH.name
    output_player_path = output_dir / DETAILED_PLAYER_OUTPUT_PATH.name
    sample_match_path = output_dir / SAMPLE_MATCH_PATH.name

    effective_horizon = None
    if not SIMULATE_ALL_FUTURE_GWS:
        effective_horizon = args.horizon_gws if args.horizon_gws is None or args.horizon_gws > 0 else None

    match_rows, player_rows, sample_log = run_detailed_simulator(
        fixture_path=args.fixture_path,
        current_teams_path=args.current_teams_path,
        current_players_path=args.current_players_path,
        team_history_path=args.team_history_path,
        player_prediction_path=args.player_prediction_path,
        player_history_path=args.player_history_path,
        output_match_path=output_match_path,
        output_player_path=output_player_path,
        sample_match_path=sample_match_path,
        simulations=max(200, int(args.simulations)),
        seed=int(args.seed),
        horizon_gws=effective_horizon,
    )

    print(f"Detailed simulated fixtures: {len(match_rows)}")
    print(f"Detailed player outcome rows: {len(player_rows)}")
    print(f"Match output: {output_match_path.resolve()}")
    print(f"Player output: {output_player_path.resolve()}")
    print(f"Sample match log: {sample_match_path.resolve()}")
    if sample_log:
        print("\n--- One full simulated match (first fixture) ---")
        for line in sample_log:
            print(line)


if __name__ == "__main__":
    main()
