
import pandas as pd
import numpy as np
import xgboost as xgb
from sklearn.preprocessing import StandardScaler
from xgboost import XGBClassifier
from datetime import datetime, timedelta
from sklearn.preprocessing import LabelEncoder
import pytz
from GenerateConfig import date_filter as config_date_filter
from GenerateConfig import MAX_PENALTY_TAKER_SHARE, MAX_TEAM_PENALTY_RATE, POSITION_EVENT_BONUS,POINTS_RULES
from pathlib import Path
from Generate_StatFullSimulator import run as run_stat_full_simulation
from scipy.stats import poisson
from sklearn.impute import SimpleImputer

# criterion = nn.L1Loss()
from sklearn.pipeline import Pipeline


from sklearn.metrics import mean_squared_error, mean_absolute_error,r2_score
from xgboost import XGBRegressor
from scipy.stats import norm

from sklearn.svm import SVR
from sklearn.linear_model import ElasticNet



class DefconEnsemble:
    """
    Vektet ensemble av:
    - SVR
    - XGBoost
    - Elastic Net
    """

    def __init__(
        self,
        svr_model,
        xgb_model,
        elastic_net_model,
        svr_weight=0.3,
        xgb_weight=0.4,
        elastic_net_weight=0.3
    ):
        weights = np.array(
            [
                svr_weight,
                xgb_weight,
                elastic_net_weight
            ],
            dtype=float
        )

        if np.any(weights < 0):
            raise ValueError(
                "Ensemblevektene kan ikke være negative."
            )

        if weights.sum() == 0:
            raise ValueError(
                "Minst én ensemblevekt må være større enn 0."
            )

        # Normaliser vektene slik at de alltid summerer til 1
        weights = weights / weights.sum()

        self.svr_model = svr_model
        self.xgb_model = xgb_model
        self.elastic_net_model = elastic_net_model

        self.svr_weight = weights[0]
        self.xgb_weight = weights[1]
        self.elastic_net_weight = weights[2]

    def predict(self, X):
        """
        Returnerer ensembleprediksjonen.
        """
        svr_pred = self.svr_model.predict(X)
        xgb_pred = self.xgb_model.predict(X)
        elastic_net_pred = self.elastic_net_model.predict(X)

        ensemble_pred = (
            self.svr_weight * svr_pred
            + self.xgb_weight * xgb_pred
            + self.elastic_net_weight * elastic_net_pred
        )

        return ensemble_pred

    def predict_components(self, X):
        """
        Returnerer prediksjonen fra hver modell,
        samt den vektede ensembleprediksjonen.
        """
        svr_pred = self.svr_model.predict(X)
        xgb_pred = self.xgb_model.predict(X)
        elastic_net_pred = self.elastic_net_model.predict(X)

        ensemble_pred = (
            self.svr_weight * svr_pred
            + self.xgb_weight * xgb_pred
            + self.elastic_net_weight * elastic_net_pred
        )

        return {
            "svr_pred": svr_pred,
            "xgb_pred": xgb_pred,
            "elastic_net_pred": elastic_net_pred,
            "ensemble_pred": ensemble_pred
        }


def train_defcon_ensemble_model(
    path="testML4.csv",
    svr_weight=0.3,
    xgb_weight=0.4,
    elastic_net_weight=0.3,
    elastic_net_alpha=0.01,
    elastic_net_l1_ratio=0.5
):
    # ---------------------------------------------------------
    # 1. Les data
    # ---------------------------------------------------------
    df = pd.read_csv(path)

    df["kickoff_time"] = pd.to_datetime(
        df["kickoff_time"],
        format="mixed",
        utc=True,
        errors="coerce"
    )

    df = df.dropna(
        subset=["kickoff_time"]
    ).copy()

    df = df[
        df["kickoff_time"]
        >= pd.Timestamp("2025-10-01", tz="UTC")
    ].copy()

    if df.empty:
        raise ValueError(
            "Ingen observasjoner gjenstår etter datofilteret."
        )

    # ---------------------------------------------------------
    # 2. Datofilter
    # ---------------------------------------------------------
    max_date = df["kickoff_time"].max()

    cutoff = (
        max_date.to_period("M")
    ).to_timestamp().tz_localize("UTC")

    # Samme datologikk som i originalkoden
    df = df[
        df["kickoff_time"] <= cutoff
    ].copy()

    df = df[
        df["Team_defcon"] > 0
    ].copy()

    if df.empty:
        raise ValueError(
            "Ingen observasjoner gjenstår etter alle filtre."
        )

    # Sorter før shift
    df = df.sort_values(
        ["name", "kickoff_time"]
    ).copy()

    # ---------------------------------------------------------
    # 3. Features
    # ---------------------------------------------------------
    shift_cols = [
        "Share_of_Defcon_Short",
        "Share_of_Defcon",
        "defcon_avg",
        "defcon_avg_hit_rate",
        "defcon_hit_rate_T2",
        "defcon_hit_rate_T3",
        "Defcon_Statistics_Index_dec"

    ]

    features = [
        "Share_of_Defcon_Short",
        "Share_of_Defcon",
        "defcon_avg",
        "defcon_avg_hit_rate",
        "defcon_hit_rate_T2",
        "defcon_hit_rate_T3",
        "Defcon_Statistics_Index_dec",
        "minutes",
        "Rolling_Defcon_For",
        "Opponent_defcon"
    ]

    needed_cols = [
        "name",
        "kickoff_time",
        "Team_defcon",
        "defcon"
    ] + features

    missing_cols = [
        col
        for col in needed_cols
        if col not in df.columns
    ]

    if missing_cols:
        raise ValueError(
            f"Følgende kolonner mangler: {missing_cols}"
        )

    # Bruk verdier fra forrige kamp for hver spiller
    df[shift_cols] = (
        df.groupby("name")[shift_cols]
        .shift(1)
    )

    df = df[needed_cols].copy()

    df_train = df.dropna(
        subset=features + ["defcon"]
    ).copy()

    if df_train.empty:
        raise ValueError(
            "Ingen komplette treningsobservasjoner etter shift og dropna."
        )

    X = df_train[features]
    y = df_train["defcon"]

    def _build_svr_model():
        return Pipeline([
            (
                "scaler",
                StandardScaler()
            ),
            (
                "svr",
                SVR(
                    kernel="rbf",
                    C=1.0,
                    epsilon=0.1
                )
            )
        ])

    def _build_xgb_model():
        return XGBRegressor(
            n_estimators=200,
            max_depth=5,
            learning_rate=0.05,
            subsample=0.8,
            colsample_bytree=0.8,
            objective="reg:squarederror",
            eval_metric="rmse",
            random_state=42,
            n_jobs=-1
        )

    def _build_elastic_net_model():
        return Pipeline([
            (
                "scaler",
                StandardScaler()
            ),
            (
                "elastic_net",
                ElasticNet(
                    alpha=elastic_net_alpha,
                    l1_ratio=elastic_net_l1_ratio,
                    max_iter=10000,
                    random_state=42
                )
            )
        ])

    # ---------------------------------------------------------
    # 3b. Residualer for trening/test
    # ---------------------------------------------------------
    residual_export_cols = [
        "dataset_split",
        "name",
        "kickoff_time",
        "Team_defcon",
        "defcon"
    ] + features + [
        "svr_pred",
        "xgb_pred",
        "elastic_net_pred",
        "ensemble_pred",
        "svr_error",
        "xgb_error",
        "elastic_net_error",
        "ensemble_error"
    ]

    df_eval = df_train.sort_values(
        ["kickoff_time", "name"]
    ).reset_index(drop=True)

    if len(df_eval) == 1:
        eval_train = df_eval.copy()
        eval_test = df_eval.iloc[0:0].copy()
    else:
        split_idx = max(
            1,
            min(int(len(df_eval) * 0.8), len(df_eval) - 1)
        )
        eval_train = df_eval.iloc[:split_idx].copy()
        eval_test = df_eval.iloc[split_idx:].copy()

    X_eval_train = eval_train[features]
    y_eval_train = eval_train["defcon"]

    residual_frames = []

    svr_eval_model = _build_svr_model()
    xgb_eval_model = _build_xgb_model()
    elastic_net_eval_model = _build_elastic_net_model()

    svr_eval_model.fit(X_eval_train, y_eval_train)
    xgb_eval_model.fit(X_eval_train, y_eval_train)
    elastic_net_eval_model.fit(X_eval_train, y_eval_train)

    ensemble_eval_model = DefconEnsemble(
        svr_model=svr_eval_model,
        xgb_model=xgb_eval_model,
        elastic_net_model=elastic_net_eval_model,
        svr_weight=svr_weight,
        xgb_weight=xgb_weight,
        elastic_net_weight=elastic_net_weight
    )

    for split_name, split_df in [
        ("train", eval_train),
        ("test", eval_test)
    ]:
        if split_df.empty:
            continue

        split_predictions = ensemble_eval_model.predict_components(
            split_df[features]
        )
        split_out = split_df.copy()
        split_out["dataset_split"] = split_name
        split_out["svr_pred"] = split_predictions["svr_pred"]
        split_out["xgb_pred"] = split_predictions["xgb_pred"]
        split_out["elastic_net_pred"] = split_predictions["elastic_net_pred"]
        split_out["ensemble_pred"] = split_predictions["ensemble_pred"]
        split_out["svr_error"] = (
            split_out["defcon"] - split_out["svr_pred"]
        )
        split_out["xgb_error"] = (
            split_out["defcon"] - split_out["xgb_pred"]
        )
        split_out["elastic_net_error"] = (
            split_out["defcon"] - split_out["elastic_net_pred"]
        )
        split_out["ensemble_error"] = (
            split_out["defcon"] - split_out["ensemble_pred"]
        )
        residual_frames.append(
            split_out[residual_export_cols]
        )

    pd.concat(
        residual_frames,
        ignore_index=True
    ).to_csv(
        "Defcon_Players_residuals.csv",
        index=False
    )

    # ---------------------------------------------------------
    # 4. SVR
    # ---------------------------------------------------------
    svr_model = _build_svr_model()

    # ---------------------------------------------------------
    # 5. XGBoost
    # ---------------------------------------------------------
    xgb_model = _build_xgb_model()

    # ---------------------------------------------------------
    # 6. Elastic Net
    # ---------------------------------------------------------
    # Elastic Net er følsom for skala, så StandardScaler brukes.
    elastic_net_model = _build_elastic_net_model()

    # ---------------------------------------------------------
    # 7. Tren alle modellene
    # ---------------------------------------------------------
    svr_model.fit(X, y)
    xgb_model.fit(X, y)
    elastic_net_model.fit(X, y)

    ensemble_model = DefconEnsemble(
        svr_model=svr_model,
        xgb_model=xgb_model,
        elastic_net_model=elastic_net_model,
        svr_weight=svr_weight,
        xgb_weight=xgb_weight,
        elastic_net_weight=elastic_net_weight
    )

    # ---------------------------------------------------------
    # 8. Prediksjoner
    # ---------------------------------------------------------
    predictions = ensemble_model.predict_components(X)

    df_train["svr_pred"] = predictions["svr_pred"]
    df_train["xgb_pred"] = predictions["xgb_pred"]
    df_train["elastic_net_pred"] = predictions[
        "elastic_net_pred"
    ]
    df_train["ensemble_pred"] = predictions[
        "ensemble_pred"
    ]

    df_train["svr_error"] = (
        df_train["defcon"] - df_train["svr_pred"]
    )

    df_train["xgb_error"] = (
        df_train["defcon"] - df_train["xgb_pred"]
    )

    df_train["elastic_net_error"] = (
        df_train["defcon"]
        - df_train["elastic_net_pred"]
    )

    df_train["ensemble_error"] = (
        df_train["defcon"]
        - df_train["ensemble_pred"]
    )

    sigma = df_train["ensemble_error"].std()

    # ---------------------------------------------------------
    # 9. Evaluer alle modellene
    # ---------------------------------------------------------
    model_predictions = {
        "SVR": df_train["svr_pred"],
        "XGBoost": df_train["xgb_pred"],
        "Elastic Net": df_train["elastic_net_pred"],
        "Ensemble": df_train["ensemble_pred"]
    }

    results = []

    for model_name, pred in model_predictions.items():
        errors = y - pred

        results.append({
            "Model": model_name,
            "MAE": mean_absolute_error(y, pred),
            "RMSE": np.sqrt(
                mean_squared_error(y, pred)
            ),
            "R2": r2_score(y, pred),
            "Sigma": errors.std()
        })

    results_df = (
        pd.DataFrame(results)
        .sort_values(
            ["MAE", "RMSE"]
        )
        .reset_index(drop=True)
    )

    # ---------------------------------------------------------
    # 10. Skriv ut resultatene
    # ---------------------------------------------------------
    print("\n" + "=" * 80)
    print("HISTORISK MODELLYTELSE")
    print("=" * 80)

    print(
        results_df.round(4).to_string(
            index=False
        )
    )

    print("\n" + "=" * 80)
    print("ENSEMBLEVEKTER")
    print("=" * 80)

    print(
        f"SVR:         "
        f"{ensemble_model.svr_weight:.4f}"
    )
    print(
        f"XGBoost:     "
        f"{ensemble_model.xgb_weight:.4f}"
    )
    print(
        f"Elastic Net: "
        f"{ensemble_model.elastic_net_weight:.4f}"
    )

    print("\nElastic Net-parametere")
    print(f"Alpha:    {elastic_net_alpha}")
    print(f"L1 ratio: {elastic_net_l1_ratio}")

    print("\nAntall treningsobservasjoner:", len(df_train))

    print(
        "Treningsperiode:",
        df_train["kickoff_time"].min(),
        "til",
        df_train["kickoff_time"].max()
    )

    print("\nEnsemble sigma:", round(sigma, 4))
    print(
        "Lagret spiller-residualer til "
        "Defcon_Players_residuals.csv"
    )

    return (
        ensemble_model,
        sigma,
        results_df,
        df_train
    )
def Generate_Saves_Models(
    team_data_path="Team_data_newest3.csv",
    fixture_path="Fantasy_season_Fixtures_EXPANDED.csv",
    current_team_path=r"Raw_Data_26\current_teams.csv",
    output_file="Saves_preds.csv"
):

    # ==========================================
    # 1. ORIGINAL POISSON MODEL
    # ==========================================

    INTERCEPT = -0.549094
    B_OWN_SAVES = 0.264615
    B_OPP_SAVES_AGAINST = 0.289977
    B_OPP_XG = -0.048749

    features = [
        "own_Rolling_Saves",
        "opponent_Rolling_Saves_Against",
        "opponent_XG_avg"
    ]

    # ==========================================
    # 2. LOAD UPCOMING FIXTURES
    # ==========================================

    fixtures = pd.read_csv(fixture_path)[
        [
            "code",
            "event",
            "team_a",
            "team_h",
            "finished"
        ]
    ].copy()

    # Handle boolean values and CSV strings
    finished = (
        fixtures["finished"]
        .astype(str)
        .str.strip()
        .str.lower()
        .isin(["true", "1", "yes"])
    )

    fixtures = fixtures[
        ~finished
    ].copy()

    fixtures = fixtures.rename(
        columns={"code": "fix_id"}
    )

    for col in ["team_a", "team_h"]:
        fixtures[col] = pd.to_numeric(
            fixtures[col],
            errors="coerce"
        )

    fixtures = fixtures.dropna(
        subset=["team_a", "team_h"]
    )

    # ==========================================
    # 3. TEAM ID -> TEAM CODE MAPPING
    # ==========================================

    teams = pd.read_csv(current_team_path)[
        ["id", "code", "name"]
    ].copy()

    teams[["id", "code"]] = teams[
        ["id", "code"]
    ].apply(
        pd.to_numeric,
        errors="coerce"
    )

    teams = teams.dropna(
        subset=["id", "code"]
    ).drop_duplicates(
        subset=["id"],
        keep="last"
    )

    # Attach away team
    f = fixtures.merge(
        teams.add_suffix("_away"),
        left_on="team_a",
        right_on="id_away",
        how="left",
        validate="many_to_one"
    )

    # Attach home team
    f = f.merge(
        teams.add_suffix("_home"),
        left_on="team_h",
        right_on="id_home",
        how="left",
        validate="many_to_one"
    )

    # ==========================================
    # 4. LOAD LATEST TEAM STATISTICS
    # ==========================================

    stats = pd.read_csv(team_data_path)

    stats["code"] = pd.to_numeric(
        stats["code"],
        errors="coerce"
    )

    if "kickoff_time" in stats.columns:

        stats["kickoff_time"] = pd.to_datetime(
            stats["kickoff_time"],
            errors="coerce",
            utc=True
        )

        stats = stats.sort_values(
            "kickoff_time"
        )

    # Latest row per team
    stats = stats.drop_duplicates(
        subset=["code"],
        keep="last"
    )

    stat_columns = [
        "code",
        "Rolling_Saves",
        "Rolling_Saves_Against",
        "XG_avg",
        "XGC_avg"
    ]

    s = stats[stat_columns].copy()

    for col in stat_columns:
        s[col] = pd.to_numeric(
            s[col],
            errors="coerce"
        )

    # ==========================================
    # 5. MERGE AWAY AND HOME STATISTICS
    # ==========================================

    f = f.merge(
        s.add_suffix("_away"),
        on="code_away",
        how="left",
        validate="many_to_one"
    )

    f = f.merge(
        s.add_suffix("_home"),
        on="code_home",
        how="left",
        validate="many_to_one"
    )

    # ==========================================
    # 6. ONE ROW PER TEAM PER FIXTURE
    # ==========================================

    def make_rows(side, opponent_side, home_away):

        return pd.DataFrame({

            "fix_id": f["fix_id"],
            "event": f["event"],

            "team_code": f[f"code_{side}"],
            "team_name": f[f"name_{side}"],

            "opponent_code":
                f[f"code_{opponent_side}"],

            "opponent_name":
                f[f"name_{opponent_side}"],

            "home_away": home_away,

            # Main prediction features
            "own_Rolling_Saves":
                f[f"Rolling_Saves_{side}"],

            "opponent_Rolling_Saves_Against":
                f[
                    f"Rolling_Saves_Against_{opponent_side}"
                ],

            "opponent_XG_avg":
                f[f"XG_avg_{opponent_side}"],

            # Additional informational features
            "own_XG_avg":
                f[f"XG_avg_{side}"],

            "own_XGC_avg":
                f[f"XGC_avg_{side}"],

            "opponent_XGC_avg":
                f[f"XGC_avg_{opponent_side}"]

        })

    pred = pd.concat(
        [
            make_rows("away", "home", "A"),
            make_rows("home", "away", "H")
        ],
        ignore_index=True
    )

    # ==========================================
    # 7. CONVERT FEATURES TO NUMERIC
    # ==========================================

    numeric_columns = [
        "own_Rolling_Saves",
        "opponent_Rolling_Saves_Against",
        "opponent_XG_avg",
        "own_XG_avg",
        "own_XGC_avg",
        "opponent_XGC_avg"
    ]

    pred[numeric_columns] = pred[
        numeric_columns
    ].apply(
        pd.to_numeric,
        errors="coerce"
    )

    # All three formula inputs are required.
    # Do not silently replace missing values.
    valid = pred[features].notna().all(axis=1)

    pred["prediction_status"] = np.where(
        valid,
        "OK",
        "MISSING_FEATURES"
    )

    # ==========================================
    # 8. PREDICT EXPECTED SAVES
    # ==========================================

    pred["saves_prediction"] = np.nan

    own = pred.loc[valid, "own_Rolling_Saves"]
    against = pred.loc[valid, "opponent_Rolling_Saves_Against"]
    opp_xg = pred.loc[valid, "opponent_XG_avg"]
    home = pred.loc[valid, "home_away"].eq("H").astype(float)

    original_mean = np.exp(
        INTERCEPT + B_OWN_SAVES * own + B_OPP_SAVES_AGAINST * against + B_OPP_XG * opp_xg
    )
    # Poisson fit on 3,147 full-match keeper observations through 2026-12-21.
    # The home flag refers to the keeper's team.
    venue_mean = np.exp(
        -0.04584723719731801
        + 0.18740751551654597 * own
        + 0.13895170152623373 * against
        + 0.16785668156112885 * opp_xg
        - 0.18598941206369576 * home
    )
    # Both the probabilities below and the simulator use this same Poisson mean.
    pred.loc[valid, "saves_prediction"] = 0.5 * original_mean + 0.5 * venue_mean

    # ==========================================
    # 9. POISSON PROBABILITIES
    # ==========================================

    pred["prob_saves_3_plus"] = np.nan
    pred["prob_saves_6_plus"] = np.nan

    lam = pred.loc[valid, "saves_prediction"]

    # P(S >= 3)
    pred.loc[
        valid,
        "prob_saves_3_plus"
    ] = poisson.sf(2, lam)

    # P(S >= 6)
    pred.loc[
        valid,
        "prob_saves_6_plus"
    ] = poisson.sf(5, lam)

    # Percentages
    pred["prob_saves_3_plus_pct"] = (
        pred["prob_saves_3_plus"] * 100
    )

    pred["prob_saves_6_plus_pct"] = (
        pred["prob_saves_6_plus"] * 100
    )

    # ==========================================
    # 10. PREDICTION RATIO
    # ==========================================

    pred["saves_prediction_ratio"] = (
        pred["saves_prediction"]
        /
        pred["own_Rolling_Saves"].replace(
            0,
            np.nan
        )
    )

    # ==========================================
    # 11. SORT AND ROUND
    # ==========================================

    pred = pred.sort_values(
        [
            "event",
            "fix_id",
            "home_away",
            "team_name"
        ],
        na_position="last"
    ).reset_index(drop=True)

    output_numeric_cols = (
        numeric_columns
        + [
            "saves_prediction",
            "saves_prediction_ratio",
            "prob_saves_3_plus",
            "prob_saves_6_plus",
            "prob_saves_3_plus_pct",
            "prob_saves_6_plus_pct"
        ]
    )

    pred[output_numeric_cols] = pred[
        output_numeric_cols
    ].round(6)

    # ==========================================
    # 12. SAVE OUTPUT
    # ==========================================

    pred.to_csv(
        output_file,
        index=False
    )

    print("\n========== FUTURE SAVES PREDICTIONS ==========")

    display_columns = [
        "event",
        "team_name",
        "opponent_name",
        "home_away",
        "saves_prediction",
        "prob_saves_3_plus_pct",
        "prob_saves_6_plus_pct",
        "prediction_status"
    ]

    print(
        pred[display_columns].to_string(
            index=False
        )
    )

    print(f"\nFixtures: {len(fixtures)}")
    print(f"Team predictions: {len(pred)}")
    print(f"Valid predictions: {valid.sum()}")
    print(f"Saved to: {output_file}")

    return pred
def Generate_Defensive_Contribution_Models(
    training_file="Team_data_transformed2.csv",
    team_data_path="Team_data_newest3.csv",
    fixture_path="Fantasy_season_Fixtures_EXPANDED.csv",
    current_team_path=r"Raw_Data_26\current_teams.csv",
    output_file="Defcon_preds.csv"
):
    features = [
        "own_Rolling_Defcon_for",
        "opponent_Rolling_Defcon_against",
        "own_XG_avg", "own_XGC_avg",
        "opponent_XG_avg", "opponent_XGC_avg"
    ]
    target = "defensive_contribution"

    # Historical data + opponent stats
    df = pd.read_csv(training_file)
    df["kickoff_time"] = pd.to_datetime(df["kickoff_time"], errors="coerce", utc=True)
    df = df[df["kickoff_time"] > pd.Timestamp("2025-09-30", tz="UTC")].copy()
    df[["code", "opponent"]] = df[["code", "opponent"]].apply(pd.to_numeric, errors="coerce")
    df = df.dropna(subset=["code", "opponent"])
    df[["code", "opponent"]] = df[["code", "opponent"]].astype(int)
    df["_date"] = df["kickoff_time"].dt.normalize()

    opp = df[["_date", "code", "Rolling_Defcon_against", "XG_avg", "XGC_avg"]].rename(columns={
        "code": "opponent",
        "Rolling_Defcon_against": "opponent_Rolling_Defcon_against",
        "XG_avg": "opponent_XG_avg",
        "XGC_avg": "opponent_XGC_avg"
    }).drop_duplicates(["_date", "opponent"], keep="last")

    df = df.merge(opp, on=["_date", "opponent"], how="left").rename(columns={
        "Rolling_Defcon_for": "own_Rolling_Defcon_for",
        "XG_avg": "own_XG_avg",
        "XGC_avg": "own_XGC_avg"
    })

    df[features + [target]] = df[features + [target]].apply(pd.to_numeric, errors="coerce")
    df = df.dropna(subset=[target, "opponent_Rolling_Defcon_against"]).sort_values("kickoff_time")

    # Time-ordered test
    split = max(1, min(int(len(df) * .8), len(df) - 1))
    train, test = df.iloc[:split], df.iloc[split:]
    imputer = SimpleImputer(strategy="median")
    X_train = imputer.fit_transform(train[features])
    X_test = imputer.transform(test[features])

    model = XGBRegressor(
        objective="reg:squarederror",
        n_estimators=300, learning_rate=.03, max_depth=3,
        min_child_weight=5, subsample=.8, colsample_bytree=.8,
        reg_alpha=.1, reg_lambda=1, random_state=42, n_jobs=-1
    )
    model.fit(X_train, train[target])

    train_pred = model.predict(X_train)
    p = model.predict(X_test)
    print(f"XGBoost | MAE {mean_absolute_error(test[target], p):.4f} | "
          f"RMSE {np.sqrt(mean_squared_error(test[target], p)):.4f} | "
          f"R² {r2_score(test[target], p):.4f}")

    team_residual_base_cols = [
        col
        for col in [
            "kickoff_time",
            "name",
            "code",
            "opponent",
            target
        ]
        if col in df.columns
    ]

    train_residuals = train[
        team_residual_base_cols + features
    ].copy()
    train_residuals["dataset_split"] = "train"
    train_residuals["prediction"] = train_pred
    train_residuals["residual"] = (
        train_residuals[target]
        - train_residuals["prediction"]
    )

    test_residuals = test[
        team_residual_base_cols + features
    ].copy()
    test_residuals["dataset_split"] = "test"
    test_residuals["prediction"] = p
    test_residuals["residual"] = (
        test_residuals[target]
        - test_residuals["prediction"]
    )

    pd.concat(
        [train_residuals, test_residuals],
        ignore_index=True
    ).to_csv(
        "Defcon_Teams_residuals.csv",
        index=False
    )
    print(
        "Saved residuals to Defcon_Teams_residuals.csv"
    )

    # Refit all history
    X_all = imputer.fit_transform(df[features])
    model.fit(X_all, df[target])

    print("\nFeature importance:")
    print(pd.Series(model.feature_importances_, index=features).sort_values(ascending=False))

    # Fixtures: fixture code becomes fix_id
    fixtures = pd.read_csv(fixture_path)[["code", "event", "team_a", "team_h", "finished"]]
    fixtures = fixtures[~fixtures["finished"].fillna(False).astype(bool)].rename(columns={"code": "fix_id"})

    teams = pd.read_csv(current_team_path)[["id", "code", "name"]]
    teams[["id", "code"]] = teams[["id", "code"]].apply(pd.to_numeric, errors="coerce")

    f = fixtures.merge(
        teams.add_suffix("_away"), left_on="team_a", right_on="id_away", how="left"
    ).merge(
        teams.add_suffix("_home"), left_on="team_h", right_on="id_home", how="left"
    )

    # Latest stats per team
    stats = pd.read_csv(team_data_path)
    stats["code"] = pd.to_numeric(stats["code"], errors="coerce")
    if "kickoff_time" in stats:
        stats["kickoff_time"] = pd.to_datetime(stats["kickoff_time"], errors="coerce", utc=True)
        stats = stats.sort_values("kickoff_time")
    stats = stats.drop_duplicates("code", keep="last")

    s = stats[["code", "Rolling_Defcon_for", "Rolling_Defcon_against", "XG_avg", "XGC_avg"]]
    f = f.merge(s.add_suffix("_away"), left_on="code_away", right_on="code_away", how="left")
    f = f.merge(s.add_suffix("_home"), left_on="code_home", right_on="code_home", how="left")

    # One row per team per fixture
    def rows(side, opp, ha):
        return pd.DataFrame({
            "fix_id": f["fix_id"],
            "event": f["event"],
            "team_code": f[f"code_{side}"],
            "team_name": f[f"name_{side}"],
            "opponent_code": f[f"code_{opp}"],
            "opponent_name": f[f"name_{opp}"],
            "home_away": ha,
            "own_Rolling_Defcon_for": f[f"Rolling_Defcon_for_{side}"],
            "opponent_Rolling_Defcon_against": f[f"Rolling_Defcon_against_{opp}"],
            "own_XG_avg": f[f"XG_avg_{side}"],
            "own_XGC_avg": f[f"XGC_avg_{side}"],
            "opponent_XG_avg": f[f"XG_avg_{opp}"],
            "opponent_XGC_avg": f[f"XGC_avg_{opp}"]
        })

    pred = pd.concat([rows("away", "home", "A"), rows("home", "away", "H")], ignore_index=True)
    pred[features] = pred[features].apply(pd.to_numeric, errors="coerce")

    valid = pred["own_Rolling_Defcon_for"].notna()
    pred["defcon_prediction"] = np.nan
    pred.loc[valid, "defcon_prediction"] = model.predict(imputer.transform(pred.loc[valid, features]))
    pred["defcon_prediction_ratio"] = pred["defcon_prediction"] / pred["own_Rolling_Defcon_for"].replace(0, np.nan)

    pred = pred.sort_values(["event", "fix_id", "home_away", "team_name"]).reset_index(drop=True)
    pred[features + ["defcon_prediction", "defcon_prediction_ratio"]] = \
        pred[features + ["defcon_prediction", "defcon_prediction_ratio"]].round(6)

    pred.to_csv(output_file, index=False)
    print(f"\nSaved {len(pred)} predictions to {output_file}")
    return model, df, pred

# -------------------------------------------------------------
# Tren med like vekter
# -------------------------------------------------------------


def _resolve_config_date_filter(value):
    if value is None:
        return None

    if isinstance(value, (pd.Timestamp, datetime)):
        ts = pd.Timestamp(value)
        return ts.tz_localize("UTC") if ts.tzinfo is None else ts.tz_convert("UTC")

    raw = str(value).strip()
    if not raw:
        return None

    parsed = pd.to_datetime(raw, utc=True, errors="coerce")
    if pd.notna(parsed):
        return parsed

    parsed_dayfirst = pd.to_datetime(raw, utc=True, errors="coerce", dayfirst=True)
    if pd.notna(parsed_dayfirst):
        return parsed_dayfirst

    raise ValueError(
        f"Could not parse date_filter from GenerateConfig.py: {value!r}. "
        "Expected a valid date string or date/datetime object."
    )






def train_share_model(
    data_path,
    model_type="Goals",  # "Goals" or "Assist"
    output_predictions_path=None,
    output_largest_errors_path=None,
    output_importance_path=None,
    date_col="kickoff_time",
    train_start=None,
    train_end=None,
    test_start=None,
    test_end=None,
    xgb_params=None
):
    model_type = model_type.lower().strip()
    config_split_date = _resolve_config_date_filter(config_date_filter)

    if model_type not in ["goals", "goal", "assist", "assists"]:
        raise ValueError("model_type must be 'Goals' or 'Assist'")

    df = pd.read_csv(data_path).copy()

    df[date_col] = pd.to_datetime(
        df[date_col],
        format="mixed",
        utc=True
    )

    df = df.sort_values(
        ["name", date_col]
    ).reset_index(drop=True)

    # =========================
    # Shift leakage-sensitive columns
    # =========================

    shift_cols = [
        "Share_of_XG",
        "Share_of_XG_Short",
        "Goal_Statistics",
        "Rolling_adjusted_XG",
        "Share_of_XA",
        "Share_of_XA_Short",
        "Assist_Statistics",
        "Rolling_adjusted_XA"
    ]

    existing_shift_cols = [
        c for c in shift_cols
        if c in df.columns
    ]

    for col in existing_shift_cols:
        df[col] = (
            df.groupby("name")[col]
            .shift(1)
        )

    # =========================
    # Model-specific setup
    # =========================

    if model_type in ["goals", "goal"]:
        target_col = "XGSHARE"

        required_for_target = ["expected_goals", "Team_XG"]

        missing_target_cols = [
            c for c in required_for_target
            if c not in df.columns
        ]

        if missing_target_cols:
            raise ValueError(
                f"Missing columns needed to calculate XGSHARE: {missing_target_cols}"
            )

        df[target_col] = (
            df["expected_goals"] / df["Team_XG"]
        ).clip(upper=0.5)

        feature_cols = [
            "minutes",
            "Share_of_XG",
            "Share_of_XG_Short",
            "Goal_Statistics",
            "Rolling_adjusted_XG"
        ]

        model_label = "Goals"

    else:
        target_col = "XASHARE"

        required_for_target = ["expected_assists", "Team_XG"]

        missing_target_cols = [
            c for c in required_for_target
            if c not in df.columns
        ]

        if missing_target_cols:
            raise ValueError(
                f"Missing columns needed to calculate XASHARE: {missing_target_cols}"
            )

        df[target_col] = (
            df["expected_assists"] / df["Team_XG"]
        ).clip(upper=0.5)

        feature_cols = [
            "minutes",
            "Share_of_XA",
            "Share_of_XA_Short",
            "Assist_Statistics",
            "Rolling_adjusted_XA"
        ]

        model_label = "Assist"

    if output_predictions_path is None:
        output_predictions_path = f"{model_label}_share_test_predictions.csv"

    if output_largest_errors_path is None:
        output_largest_errors_path = f"{model_label}_share_largest_errors.csv"

    if output_importance_path is None:
        output_importance_path = f"{model_label}_share_feature_importance.csv"

    required_cols = feature_cols + [target_col, date_col]

    missing = [c for c in required_cols if c not in df.columns]

    if missing:
        raise ValueError(f"Missing columns in {data_path}: {missing}")

    # =========================
    # Clean data
    # =========================

    df = df.replace([np.inf, -np.inf], np.nan)
    df = df.dropna(subset=required_cols).copy()

    # =========================
    # Train filter
    # =========================

    train_df = df.copy()
    if train_end is None and config_split_date is not None:
        train_end = config_split_date

    if train_start is not None:
        train_start = pd.to_datetime(train_start, utc=True)
        train_df = train_df[train_df[date_col] >= train_start].copy()

    if train_end is not None:
        train_end = pd.to_datetime(train_end, utc=True)
        train_df = train_df[train_df[date_col] < train_end].copy()

    # =========================
    # Test filter
    # =========================

    test_df = df.copy()
    if test_start is None and config_split_date is not None:
        test_start = config_split_date

    if test_start is not None:
        test_start = pd.to_datetime(test_start, utc=True)
        test_df = test_df[test_df[date_col] >= test_start].copy()

    if test_end is not None:
        test_end = pd.to_datetime(test_end, utc=True)
        test_df = test_df[test_df[date_col] < test_end].copy()

    if len(train_df) == 0:
        raise ValueError("No training rows after date filtering.")

    if len(test_df) == 0:
        raise ValueError("No test rows after date filtering.")

    # =========================
    # Train model
    # =========================

    X_train = train_df[feature_cols]
    y_train = train_df[target_col]

    X_test = test_df[feature_cols]
    y_test = test_df[target_col]

    if xgb_params is None:
        xgb_params = {
            "objective": "reg:squarederror",
            "n_estimators": 500,
            "learning_rate": 0.03,
            "max_depth": 4,
            "min_child_weight": 5,
            "subsample": 0.8,
            "colsample_bytree": 0.8,
            "reg_alpha": 0.1,
            "reg_lambda": 2.0,
            "gamma": 0.05,
            "random_state": 42,
            "n_jobs": -1
        }

    model = XGBRegressor(**xgb_params)
    model.fit(X_train, y_train)

    test_pred = model.predict(X_test)

    mse = mean_squared_error(y_test, test_pred)
    mae = mean_absolute_error(y_test, test_pred)

    print(f"\n{model_label} share model results")
    print("Target:", target_col)
    print("Features:", feature_cols)
    print("Train rows:", len(train_df))
    print("Test rows:", len(test_df))
    print("MSE:", mse)
    print("MAE:", mae)

    # =========================
    # Feature importance
    # =========================

    feature_importance = pd.DataFrame({
        "feature": feature_cols,
        "importance": model.feature_importances_
    }).sort_values(
        "importance",
        ascending=False
    ).reset_index(drop=True)

    print("\nFeature importance")
    print(feature_importance)

    # =========================
    # Test prediction dataframe
    # =========================

    prediction_df = pd.DataFrame(index=test_df.index)

    extra_cols = [
        "name",
        "player_name",
        "team",
        "Team",
        "position",
        "Position",
        "GW",
        "fix_id",
        date_col
    ]

    for col in extra_cols:
        if col in test_df.columns and col not in prediction_df.columns:
            prediction_df[col] = test_df[col].values

    prediction_df["model_type"] = model_label
    prediction_df["target_col"] = target_col
    prediction_df["actual"] = y_test.values
    prediction_df["prediction"] = test_pred

    prediction_df["error"] = (
        prediction_df["actual"] -
        prediction_df["prediction"]
    )

    prediction_df["abs_error"] = prediction_df["error"].abs()

    for col in feature_cols:
        prediction_df[col] = test_df[col].values

    prediction_df = prediction_df.sort_values(
        "abs_error",
        ascending=False
    ).reset_index(drop=True)

    prediction_df["error_rank"] = np.arange(
        1,
        len(prediction_df) + 1
    )


    return {
        "model": model,
        "model_type": model_label,
        "target_col": target_col,
        "predictions": prediction_df,
        "feature_importance": feature_importance,
        "mse": mse,
        "mae": mae,
        "features": feature_cols,
        "train_df": train_df,
        "test_df": test_df
    }
def predict_single_player(
    model_output,
    minutes,
    share,
    short_share,
    statistic,
    rolling_adjusted
):
    model = model_output["model"]
    features = model_output["features"]

    row = pd.DataFrame([{
        features[0]: minutes,
        features[1]: share,
        features[2]: short_share,
        features[3]: statistic,
        features[4]: rolling_adjusted
    }])

    pred = model.predict(row)[0]

    return float(pred)
def setup_dataset():
    df=pd.read_csv("testML4.csv").iloc[:,1:]
    max_t=df['time'].max()
    names= df['name'].unique()
    time_df=pd.DataFrame()
    for i in range(len(names)):
        name=names[i]
        first_filtered= df[df['name'] == name]
        times=[]
        filtered = first_filtered[first_filtered["minutes"] > 0]
        for g in range(len(filtered)):
            times.append(max_t-g)
        times.reverse()
        filtered["time"]=times

        time_df=pd.concat([time_df, filtered], axis=0, ignore_index=True)

    time_df.to_csv("ML_training2.csv")
def Stat_preds(is_pred, pred_variable,column_list,horizon):
    import numpy as np
    horizon=horizon
    data=pd.read_csv("Player_Prediction_set.csv").iloc[:,1:]
    team_data=pd.read_csv("Team_prediction.csv").iloc[:,1:]
    # opp_xg = data.apply(lambda row: row[22] if row[18] else row[20], axis=1)
    # opp_xgc = data.apply(lambda row: row[23] if row[18] else row[21], axis=1)
    data["opposition_xg"]=data["played_XG"].values
    data["opposition_xgc"]=data["played_XGC"].values
    data['rolling_Threat'] = data['rolling_Threat'].fillna(10)
    data['rolling_key_passes'] = data['rolling_key_passes'].fillna(0.5)
    data['rolling_ICT'] = data['rolling_ICT'].fillna(5)
    data['Rolling_creativity'] = data['Rolling_creativity'].fillna(10)
    # Tren hver andelsmodell bare for måltallet som faktisk bruker den.
    if pred_variable in ("GOALS", "Assist"):
        share_model = train_share_model(
            data_path="ML_training2.csv",
            model_type="Goals" if pred_variable == "GOALS" else "Assist",
            train_start="2022-11-01",
            train_end=None,
            test_start=None,
            test_end=None,
        )
    if pred_variable=="CBI":
        defcon_model, sigma, results, historical_predictions = (
            train_defcon_ensemble_model(
            path="testML4.csv",
            svr_weight=0.4,
            xgb_weight=0.3,
            elastic_net_weight=0.3,
            elastic_net_alpha=0.01,
            elastic_net_l1_ratio=0.5
            )   
        )
        Generate_Defensive_Contribution_Models()
        defcon_team_preds=pd.read_csv("Defcon_preds.csv")
    elif pred_variable=="Saves":
        Generate_Saves_Models()

    else:
        defcon_model, sigma=None,None

    
    
    players=data["name"].unique()
    all_preds=[]
    # Ingen videre steg leser STAT2, STAT_Pois eller CBI_debug.
    # all_preds_model=[]
    # all_preds2=[]
    # cbi_debug_rows=[]
    MSE=[]
    for i in range(len(players)):
        preds=[]
        val_preds=[]
        val_real=[]
        df=data[data["name"]==players[i]]
        df=df.sort_values(by='GW').reset_index(drop=True)
        team=df['Team'].values[-1]
        position=df["position"].values[-1]

        for h in range(len(df)):
            player_preds=[]
            # player_model=[]
            # player_preds2=[]
            player_preds.append(players[i])
            # player_preds2.append(players[i])
            GW=df["GW"].values[h]
            fix_id=df["fix_id"].values[h]
            fix_precent=df["fix_percentage"].values[h]
            player_preds.append(GW)
            player_preds.append(fix_id)
            # player_preds2.append(GW)
            # player_preds2.append(fix_id)
            # player_model.append(players[i])
            # player_model.append(GW)
            # player_model.append(fix_id)
            team_stats=team_data[(team_data["team_code"]==team) & (team_data["fixture_code"]==fix_id)].copy()

            if(len(team_stats)<1):
                team_xg=0
                team_CS=0
                other_metric=0
                
            # Tomt treff ovenfor gir likevel indeksfeil her. Kamp og lag må finnes i Team_prediction.csv.
            team_xg=team_stats["XG"].values[0]*1
            team_xgc=team_stats["XGC"].values[0]
            team_CS=team_stats["CS"].values[0]*1
            other_metric=1

            xggc=df["opposition_xgc"].values[h]

            attacking_factor=(df["opposition_xgc"].values[h]*0.4+team_xg*0.6)
            defensive_factor=(team_CS)
            fordelings_faktor=df["player_risiko"].values[0]
            if(pred_variable=="GOALS"):
                

               # base = df.loc[h, ['Rolling_adjusted_XG_share','rolling_Threat_share','rolling_XG_share','Rolling_adjusted_XG','Rolling_adjusted_XG_per90','Rolling_adjusted_Threat_per90']].to_numpy(dtype=float)      # 1D array length 4
               # row = np.hstack([base, team_xg]).reshape(1, -1)

               pred=predict_single_player(
                    share_model,
                    df['average_minutes'].values[h],
                    df['Share_of_XG'].values[h],
                    df['Share_of_XG_Short'].values[h],
                    df['Goal_Statistics'].values[h],
                    df['Rolling_adjusted_XG'].values[h]
                )
               # subset = data[(data["fix_id"] == fix_id) & (data["Team"] == team)]

               # goal_sum = (
                # subset["Goal_Index"]
                # * np.minimum(1, subset["average_minutes"] / 80)
                # ).sum()
               
               stat_pred=np.minimum(0.35,(df['Goal_Weight_Share'].values[h]))
               stat_pred_share=df['Goal_Index_Share'].values[h]
               # player_model.append(pred)
               pred=(pred*0.5+0.3*stat_pred+0.2*stat_pred_share)*0.8+0.2*df['Opp_Goal_Threat_Pos'].values[h]
               

        
               penalty_rate = np.clip(
                   df['Team_Pen_Data'].values[h], 0.0, MAX_TEAM_PENALTY_RATE
               )
               penalty_taker_share = np.clip(
                   df['Pen_Number'].values[h], 0.0, MAX_PENALTY_TAKER_SHARE
               )
               player_preds.append(
                   pred * team_xg
                   + penalty_rate * penalty_taker_share * 0.8
               )
               
               # xgind=df["Rolling_adjusted_XG_per90"].values[h]*0.5+(df["Rolling_adjusted_Threat_per90"].values[h]/100)*0.25+df["rolling_Goal_min"].values[h]*0.25
               # eta=-5.2+0.58*team_xg+5.53*xgind+0.018*90
               # player_preds2.append(pred)
               
               real_variable="expected_goals" 
               
               
            if(pred_variable=="Assist"):
               # base = df.loc[h, ['Rolling_adjusted_XA_share','Rolling_creativity_share','rolling_XA_share','Rolling_adjusted_XA','Rolling_adjusted_XA_per90','Rolling_adjusted_creativity_per90']].to_numpy(dtype=float)      # 1D array length 4
               # row = np.hstack([base, team_xg]).reshape(1, -1)
               pred=predict_single_player(
                    share_model,
                    df['average_minutes'].values[h],
                    df['Share_of_XA'].values[h],
                    df['Share_of_XA_Short'].values[h],
                    df['Assist_Statistics'].values[h],
                    df['Rolling_adjusted_XA'].values[h]
                )
               # subset = data[(data["fix_id"] == fix_id) & (data["Team"] == team)]

               # assist_sum = (
                # subset["Assist_Index"]
                # * np.minimum(1, subset["average_minutes"] / 80)
                # ).sum()
               
               stat_pred=np.minimum(0.35,(df['Assist_Weight_Share'].values[h]))
               stat_pred_share=df['Assist_Index_Share'].values[h]
               # player_model.append(pred)
               pred=(pred*0.5+0.3*stat_pred+0.2*stat_pred_share)*0.8+0.2*df['Opp_Assist_Threat_Pos'].values[h]
               player_preds.append(pred*team_xg*0.95)
               
               # eta=-5.23+0.425*team_xg+4.92*(df["Rolling_adjusted_XA_per90"].values[h]*0.33+(df["Rolling_adjusted_creativity_per90"].values[h]/100)*0.33+df["rolling_Assist_min"].values[h]*0.33)+0.019*90
               # player_preds2.append(stat_pred)
                      
               
                
    
            if(pred_variable=="GC"):
                real_variable="expected_goals_conceded"
                if(df["position"].values[0] in ["FWD"]):
                    continue
                player_preds.append(defensive_factor)
            
            if(pred_variable=="bps"):
               real_variable="bonus" 
               player_preds.append(max(df['Rolling_adjusted_BPS'].values[h]*0.4+df['Rolling_adjusted_BPS_2'].values[h]*0.6,5)*np.minimum(1, df["average_minutes"].values[h] / 80))
               
            if(pred_variable=="cards"):
               real_variable="cards" 
               player_preds.append(min(df['Rolling_cards'].values[h],0.3)*other_metric)
               
            if(pred_variable=="Saves"):
               real_variable="saves" 
               
               if position in ["GKP", "GK"]:
                    pred = np.exp(
                         -0.435141
                         + 0.3 * df["Opp_Saves_Against"].values[h]
                         + 0.3 * df["Team_Rolling_Saves"].values[h]
                         - 0.0262 * df["Team_Rolling_Saves"].values[h] * df["Opp_Saves_Against"].values[h]
                     )
               else:
                   pred=0 
               player_preds.append((1 - poisson.cdf(2, pred)) + (1 - poisson.cdf(5, pred)))


               
            if pred_variable == "CBI":
                real_variable = "cbi"

                row = pd.DataFrame([[
                    df["Share_of_Defcon_Short"].values[h],
                    df["Share_of_Defcon"].values[h],
                    df["defcon_avg"].values[h],
                    df["defcon_avg_hit_rate"].values[h],
                    df["defcon_hit_rate_T2"].values[h],
                    df["defcon_hit_rate_T3"].values[h],
                    df["Defcon_Statistics_Index_dec"].values[h],
                    df["average_minutes"].values[h],
                    df["Rolling_Team_Defcon"].values[h],
                    df["Opp_defcon"].values[h]

                ]], columns=[
                    "Share_of_Defcon_Short",
                    "Share_of_Defcon",
                    "defcon_avg",
                    "defcon_avg_hit_rate",
                    "defcon_hit_rate_T2",
                    "defcon_hit_rate_T3",
                    "Defcon_Statistics_Index_dec",
                    "minutes",
                    "Rolling_Defcon_For",
                    "Opponent_defcon"
                ]).fillna(0)

                component_preds = defcon_model.predict_components(row)
                pred = component_preds["ensemble_pred"][0]

                # cbi_debug_rows.append({
                    # "name": players[i],
                    # "GW": GW,
                    # "svr_pred": float(component_preds["svr_pred"][0]),
                    # "xgb_pred": float(component_preds["xgb_pred"][0]),
                    # "elastic_net_pred": float(component_preds["elastic_net_pred"][0]),
                    # "ensemble_pred": float(component_preds["ensemble_pred"][0]),
                # })
                
                defcon_team_preds_val=defcon_team_preds[(defcon_team_preds["team_code"]==team) & (defcon_team_preds["fix_id"]==fix_id)].copy()["defcon_prediction"].values[0]

                
                value = (
                    defcon_team_preds_val
                    *((df["Share_of_Defcon"].values[h]*0.7+0.3*df["Share_of_Defcon_Short"].values[h])*0.5
                      +0.5*df["Defcon_Weight_Share"].values[h])
                )
                """
                if position == "DEF":
                    cbi_pred = 1 - norm.cdf(9.5, loc=pred*0.7+0.3*value, scale=2.4)
                else:
                    cbi_pred = 1 - norm.cdf(11.5, loc=pred*0.7+0.3*value, scale=2.4)"""
                    
                import numpy as np
                from scipy.stats import skewnorm

                from scipy.stats import t

                # Fitted residual distribution
                DF = 5.445239499991924
                BIAS = -0.022988589029028356
                SCALE = 2.338754898323116

                def probability(mu, threshold):
                    return t.sf(
                        threshold,
                        df=DF,
                        loc=mu + BIAS,   # equivalent to mu - 0.229885...
                        scale=SCALE
                    )

                mu = pred * 0.7 + 0.3 * value

                if position == "DEF":
                    cbi_pred = probability(mu, threshold=10.0)
                else:
                    cbi_pred = probability(mu, threshold=12.0)

                player_preds.append(cbi_pred)
       
                """
                #player_preds.append((min(12,df['CBI'].values[h])**2)/12)
                opp_defcon_fac=np.minimum(1.1,1+(df['Opp_defcon'].values[h]-79)/30)

                base_pred = min(1,(df['defcon_avg_hit_rate'].values[h] *0.35+df["defcon_avg_hit_rate_T0"].values[h] * 0.3 +df["defcon_avg_hit_rate_T1"].values[h] * 0.1+df["defcon_avg_hit_rate_T2"].values[h] * 0.1+df["defcon_avg_hit_rate_T3"].values[h] * 0.15)*opp_defcon_fac) * other_metric
                z = (
                     -7.784197
                     + 0.25 * float(df["defcon_avg_hit_rate_T0"].iloc[h])
                     - 0.2 * float(df["defcon_avg_hit_rate_T1"].iloc[h])
                     + 2.697022 * float(df["defcon_avg_hit_rate_T2"].iloc[h])
                     - 0.110803 * float(df["defcon_avg_hit_rate_T3"].iloc[h])
                     + 1.65 * float(df["defcon_avg_hit_rate"].iloc[h])
                     + 0.056152 * float(df["Opp_defcon"].iloc[h]))
                pred = 1 / (1 + np.exp(-z))"""        
            if(pred_variable=="Fantasy"):
               real_variable="total_points"
               player_preds.append(df['Rolling_adjusted_Fantasy'].values[h]*0.04)
            player_preds.append(df["position"].values[0])
            # player_preds2.append(df["position"].values[0])
            # player_model.append(df["position"].values[0])
            player_preds.append(xggc)
            # player_preds2.append(xggc)
            # player_model.append(xggc)
            all_preds.append(player_preds)
            # all_preds2.append(player_preds2)
            # all_preds_model.append(player_model)
            
        
    columns=["Name", "GW", "fix_id", "pred", "position", "opp_stat"]
    data_f=pd.DataFrame(all_preds, columns=columns)
    # if(pred_variable in ["GOALS","Assist"]):
        # data_f_model=pd.DataFrame(all_preds_model, columns=columns)
        # data_f_model.to_csv(f"STAT2_{pred_variable}.csv", index=False)
        
    # if(pred_variable in ['Assist','GOALS']):
        # data_f_model=pd.DataFrame(all_preds2, columns=columns)
        # data_f_model.to_csv(f"STAT_Pois_{pred_variable}.csv", index=False)
    # if pred_variable == "CBI":
        # pd.DataFrame(cbi_debug_rows).to_csv("CBI_debug.csv", index=False)
    data_f.to_csv(f"STAT_{pred_variable}.csv", index=False)
    
def XGB_Make_dataset(position,position2):
    df=pd.read_csv("ML_training2.csv").iloc[:,1:]

    if(position in['Assist','GOALS']):
        df = df.dropna(subset=['XG_Mean_difference', 'XA_Mean_difference'])
    opp_xg = df.apply(lambda row: row[22] if row[18] else row[20], axis=1)
    opp_xgc = df.apply(lambda row: row[23] if row[18] else row[21], axis=1)

    df["opposition_xg"]=opp_xg
    df["opposition_xgc"]=opp_xgc

    trainingdf=df[["Rolling_adjusted_XG_form","Rolling_adjusted_XA_form","Cluster_XG","Cluster_XA","Threat_slope","XA_slope","XG_slope","minutes","season","opposition_xg","Average_Overscore","opposition_xgc", "rolling_form","rolling_XG","Team","name","position","Own_cluster","Cluster"
                   ,"was_home","total_points","rolling_GS","rolling_GC","rolling_XA","time","gamepos","rolling_ICT","Overscore","XGC_DEF","XGC_FWD","XGC_MID"
                   ,"Rolling_adjusted_XG2","Rolling_adjusted_XGC2","Rolling_adjusted_XA2","rolling_GS_historic","rolling_XG_historic","goals_scored","expected_goals"
                  ,"assists","rolling_Assist_historic","rolling_Assist","rolling_XA_historic","expected_assists","rolling_GC_historic","rolling_XGC_historic","clean_sheets",
                   "expected_goals_conceded", "rolling_bps","rolling_bps_historic","rolling_bonus_historic","rolling_bonus","bonus","rolling_key_passes","rolling_shots","Own_Attacking_form","Rolling_BPS_per_90"
                  ,"XG_Mean_difference","XA_Mean_difference","Shot_Mean_difference","Adjusted_XG_Mean_difference","Threat_Mean_difference","rolling_Threat2","XG_Mean","Rolling_creativity2","rolling_Adjusted_XG_historic","rolling_Adjusted_XA_historic"
                  ,"Rolling_adjusted_XG_per90","Rolling_adjusted_Threat_per90"]]
    
    
    names= df['name'].unique()
    time_df=pd.DataFrame()
    for i in range(len(names)):
        times=[]
        name=names[i]
        filtered= trainingdf[trainingdf['name'] == name].copy()
        filtered['rolling_XG'] = filtered['rolling_XG'].shift(1)
        filtered['rolling_GC'] = filtered['rolling_GC'].shift(1)
        filtered['rolling_XA'] = filtered['rolling_XA'].shift(1)
        filtered['rolling_GS_historic'] = filtered['rolling_GS_historic'].shift(1)
        filtered['rolling_XG_historic'] = filtered['rolling_XG_historic'].shift(1)
        filtered['rolling_XA_historic'] = filtered['rolling_XA_historic'].shift(1)
        filtered['rolling_Assist'] = filtered['rolling_Assist'].shift(1)
        filtered['rolling_Assist_historic'] = filtered['rolling_Assist_historic'].shift(1)
        filtered['rolling_bps'] = filtered['rolling_bps'].shift(1)
        #filtered['Rolling_adjusted_XGC'] = filtered['Rolling_adjusted_XGC'].shift(1)
        #filtered['Rolling_adjusted_XG'] = filtered['Rolling_adjusted_XG'].shift(1)
        filtered['Overscore'] = filtered['Overscore'].shift(1)
        filtered['Capped_Average_Overscore'] = np.clip(df['Average_Overscore'], None, 1.5)
        filtered['Future_XG'] = filtered['Rolling_adjusted_XG2']*filtered['opposition_xgc']
        filtered['Future_XG2'] = filtered['Rolling_adjusted_XG2']*(filtered['opposition_xgc']*0.8+0.1*filtered['Own_Attacking_form']**2)
        
        filtered['Future_XGC'] = filtered['Rolling_adjusted_XGC2']*filtered['opposition_xg']
        filtered['Future_XGA'] = filtered['Rolling_adjusted_XA2']*filtered['opposition_xgc']
        filtered['XG_diff'] = filtered["rolling_XG"]-filtered['rolling_XG_historic']
        filtered['XA_diff'] = filtered["rolling_XA"]-filtered['rolling_XA_historic']
        filtered['opposition_xgc_bucket'] = pd.cut(filtered['opposition_xgc'],bins=[0, 0.8, 1, 1.2,1.3 ,1.4,1.5 ,1.6, 1.8, 2, 3],labels=[0.4, 0.9, 1.1, 1.2,1.3, 1.5,1.6, 1.7, 1.9, 2.5],include_lowest=True)
        filtered['opposition_xg_bucket'] = pd.cut(filtered['opposition_xg'],bins=[0, 0.8, 1, 1.2,1.3 ,1.4,1.5 ,1.6, 1.8, 2, 3],labels=[0.4, 0.9, 1.1, 1.2,1.3, 1.5,1.6, 1.7, 1.9, 2.5],include_lowest=True)

        filtered['Own_Attacking_form_bucket'] = pd.cut(filtered['Own_Attacking_form'],bins=[0, 0.8, 1, 1.2,1.3 ,1.4,1.5 ,1.6, 1.8, 2, 3],labels=[0.4, 0.9, 1.1, 1.2,1.3, 1.5,1.6, 1.7, 1.9, 2.5],include_lowest=True)
        # Convert to numeric (this removes the categorical dtype)
   
        time_df=pd.concat([time_df, filtered], axis=0, ignore_index=True)
    trainingdf=time_df
    trainingdf['Team'] = trainingdf['Team'].astype('category')
    trainingdf['name'] = trainingdf['name'].astype('category')
    trainingdf['opposition_xgc_bucket'] = trainingdf['opposition_xgc_bucket'].astype(float)
    trainingdf['Own_Attacking_form_bucket'] = trainingdf['Own_Attacking_form_bucket'].astype(float)
    trainingdf['opposition_xg_bucket'] = trainingdf['opposition_xg_bucket'].astype(float)
    trainingdf['position'] = trainingdf['position'].astype('category')
    trainingdf['gamepos'] = trainingdf['gamepos'].astype('category')
    trainingdf['Shot_Mean_difference'] = trainingdf['Shot_Mean_difference'].fillna(0)
    trainingdf['Threat_Mean_difference'] = trainingdf['Threat_Mean_difference'].fillna(0)
    trainingdf['Adjusted_XG_Mean_difference'] = trainingdf['Adjusted_XG_Mean_difference'].fillna(0)
    trainingdf['XG_Mean_difference'] = trainingdf['XG_Mean_difference'].clip(lower=-1, upper=2)
    trainingdf['XA_Mean_difference'] = trainingdf['XA_Mean_difference'].clip(lower=-1, upper=3)
    trainingdf.replace([np.inf, -np.inf], 1, inplace=True)

    if(position=='GOALS'):
        trainingdf=trainingdf[trainingdf['position'].isin(["FWD", "DEF", "MID"])]
        trainingdf=trainingdf[["expected_goals","opposition_xgc","Own_Attacking_form","rolling_shots",
                               "Team","name","time","minutes","season","rolling_Threat2","position","rolling_XG_historic","Rolling_adjusted_XG2","rolling_Adjusted_XG_historic","Rolling_adjusted_XG_per90","Rolling_adjusted_Threat_per90"]]
        
        test_columns=["expected_goals","played_XGC","Own_Attacking_form","rolling_shots",
                               "Team","name","time","average_minutes","season","rolling_Threat","position","rolling_XG_historic","Rolling_adjusted_XG","rolling_Adjusted_XG_historic","Rolling_adjusted_XG_per90","Rolling_adjusted_Threat_per90"]
        target_value="expected_goals"
        
    elif(position=='Assist2'):
        trainingdf=trainingdf[trainingdf['position'].isin(["FWD", "DEF", "MID"])]
        trainingdf=trainingdf[["XA_diff","position","opposition_xgc","Own_Attacking_form","Team","name","Own_cluster","Cluster"
                   ,"time","minutes","rolling_XA_historic","XA_Mean_difference","season","rolling_key_passes","XA_slope"]]
        test_columns=["XA_diff","position","played_XGC","Own_Attacking_form","Team","name","Own_cluster","Cluster"
                   ,"time","minutes","rolling_XA_historic","XA_Mean_difference","season","rolling_key_passes","XA_slope"]
        target_value="XA_Mean_difference"
        
    elif(position=='GC'):
        trainingdf=trainingdf[trainingdf['position'] == "DEF"]
        trainingdf=trainingdf[["position","opposition_xg","Rolling_adjusted_XGC2","Team","name","Own_cluster","Cluster"
                   ,"was_home","rolling_GC","time","minutes","Future_XGC","rolling_GC_historic","rolling_XGC_historic","expected_goals_conceded","season"]]
        test_columns=["position","played_XG","Rolling_adjusted_XGC","Team","name","Own_cluster","Cluster"
                   ,"was_home","rolling_GC","time","minutes","Future_XGC","rolling_GC_historic","rolling_XGC_historic","expected_goals_conceded","season"]
        target_value="expected_goals_conceded"
        
    elif(position=='bps'):
        trainingdf=trainingdf[["opposition_xgc","position","opposition_xg","Own_Attacking_form","rolling_bonus_historic","rolling_bonus","bonus","Team","name","Own_cluster","Cluster"
                   ,"was_home","time","minutes","season","Future_XG","Future_XGA","Future_XGC","Rolling_BPS_per_90"]]
        test_columns=["played_XGC","position","played_XG","Own_Attacking_form","rolling_bonus_historic","rolling_bonus","bonus","Team","name","Own_cluster","Cluster"
                   ,"was_home","time","minutes","season","Future_XG","Future_XGA","Future_XGC","Rolling_BPS_per_90"]
        target_value="bonus"
        
    elif(position=='Fantasy'):
        trainingdf=trainingdf[["total_points","opposition_xg","opposition_xgc","position","Own_Attacking_form","rolling_bonus","Team","name","Own_cluster","Cluster"
                   ,"was_home","time","minutes","season","Future_XG","Future_XGA","Future_XGC","Rolling_adjusted_XA2","rolling_key_passes","rolling_Assist","Rolling_adjusted_XG2"
                    ,"rolling_GS","rolling_GS_historic","Rolling_adjusted_XGC2","rolling_GC","rolling_form","Rolling_BPS_per_90"]]
        test_columns=["total_points","played_XG","played_XGC","position","Own_Attacking_form","rolling_bonus","Team","name","Own_cluster","Cluster"
                   ,"was_home","time","minutes","season","Future_XG","Future_XGA","Future_XGC","Rolling_adjusted_XA","rolling_key_passes","rolling_Assist","Rolling_adjusted_XG"
                    ,"rolling_GS","rolling_GS_historic","Rolling_adjusted_XGC","rolling_GC","rolling_form","Rolling_BPS_per_90"]
        target_value="total_points"

    elif(position=='Assist'):
        trainingdf=trainingdf[trainingdf['position'].isin(["FWD", "DEF", "MID"])]
        trainingdf=trainingdf[["expected_assists","opposition_xgc","XA_slope","rolling_key_passes",
                               "Team","name","time","minutes","season","Rolling_creativity2","position","rolling_XA_historic","Cluster","Rolling_adjusted_XA2","Rolling_adjusted_XA_form","rolling_Adjusted_XA_historic"]]
        test_columns=["expected_assists","played_XGC","XA_slope","rolling_key_passes",
                               "Team","name","time","average_minutes","season","Rolling_creativity","position","rolling_XA_historic","Cluster","Rolling_adjusted_XA","Rolling_adjusted_XA_form","rolling_Adjusted_XA_historic"]
        target_value="expected_assists"
             

    else:
        trainingdf=trainingdf[["opposition_xg","opposition_xgc", "rolling_form","rolling_XG","Team","name","Own_cluster","Cluster"
                   ,"was_home","total_points","rolling_GS","rolling_XA","time","gamepos",'Future_XG',"Future_XGA"]]
        test_columns=["played_XG","played_XGC", "rolling_form","rolling_XG","Team","name","Own_cluster","Cluster"
                   ,"was_home","total_points","rolling_GS","rolling_XA","time","gamepos",'Future_XG',"Future_XGA"]
    trainingdf.to_csv("xgb_test_data.csv")
    return trainingdf,target_value,test_columns
    
def XGB_Train(rounds, eta,max_depth,gamma,min_c,dtrain,target_value,train,Y_train  ):
    if(target_value=='bonus'):
        params = {
            'objective': 'multi:softprob',
            'max_depth': max_depth,
            'eta': eta,
            'eval_metric': 'mlogloss',
            'tree_method': 'hist',
            'grow_policy': 'lossguide',
            'lambda': 2,
            'gamma': gamma,
            'min_child_weight': min_c,
            'num_class': 4
        }

        # Train using xgboost.train
        num_rounds = rounds
        xgb_model = xgb.train(params, dtrain, num_rounds)
        return xgb_model

    else:
        params = {
            'max_depth': max_depth,
            'eta': eta,
            'objective': 'reg:squarederror',  # Use 'reg:squarederror' for regression
            'eval_metric': 'rmse',             # Use 'rmse' (root mean squared error) for evaluation
            'tree_method':'hist',
            'grow_policy': 'lossguide',
            'lambda': 2, 
            'gamma':gamma,
            'min_child_weight': min_c
        }

        num_rounds = rounds
        xgb_model = xgb.train(params, dtrain, num_rounds)
        return xgb_model

def XGB_Train_Quantile(rounds, eta, max_depth, gamma, min_c, dtrain, alpha):
    params = {
        "objective": "reg:quantileerror",
        "quantile_alpha": alpha,     # 0.25 or 0.75
        "eval_metric": "quantile",
        "tree_method": "hist",
        "grow_policy": "lossguide",
        "max_depth": max_depth,
        "eta": eta,
        "lambda": 2,
        "gamma": gamma,
        "min_child_weight": min_c,
    }
    return xgb.train(params, dtrain, rounds)

def XGB_Make_Pred(trainingdf,target_value,position2,column_list,predlength,position,test_columns):
    X_train=pd.DataFrame()
    names= trainingdf['name'].unique()


    for i in range(len(names)):
        name=names[i]
        filtered= trainingdf[trainingdf['name'] == name]
        training_cutoff = filtered["time"].max() - 10
        name_df=filtered[lambda x: x.time <= training_cutoff]
        X_train=pd.concat([X_train, name_df], axis=0, ignore_index=True)
        
    full=['Mohamed_Salah','Kai_Havertz','Ollie_Watkins','Antoine_Semenyo','Bryan_Mbeumo','João Pedro_Junqueira de Jesus','Danny_Welbeck','Nicolas_Jackson','Jean-Philippe_Mateta','Dominic_Calvert-Lewin','Diogo_Teixeira da Silva'
      ,'Erling_Haaland','Alexander_Isak','Chris_Wood','Matheus_Santos Carneiro Da Cunha','Dominic_Solanke','Gabriel_dos Santos Magalhães','William_Saliba','Lucas_Digne','Ezri_Konsa Ngoyo','Lewis_Dunk','Levi_Colwill','Antonee_Robinson','Trent_Alexander-Arnold','Andrew_Robertson',
      'Joško_Gvardiol','Rico_Lewis','Diogo_Dalot Teixeira','Dan_Burn','Pedro_Porro','Rayan_Aït-Nouri','Kai_Havertz0','Gabriel_Martinelli Silva','Bukayo_Saka','Martin_Ødegaard','Morgan_Rogers','Antoine_Semenyo','Marcus_Tavernier','Bryan_Mbeumo','Noni_Madueke',
      'Cole_Palmer','Eberechi_Eze','Dwight_McNeil','Diogo_Teixeira da Silva','Luis_Díaz','Mohamed_Salah','Phil_Foden','Bruno_Borges Fernandes','Marcus_Rashford','Harvey_Barnes','Anthony_Gordon',
      'Morgan_Gibbs-White','Brennan_Johnson','Dejan_Kulusevski','James_Maddison','Jarrod_Bowen']
    
    extra=X_train[X_train['name'].isin(full)]
    extra['name'] = extra['name'].astype(str) + 'r'
    extra['name'] = extra['name'].astype('category')
    X_train=pd.concat([X_train, extra], axis=0, ignore_index=True)

    full=['Mohamed_Salah']
    extra=X_train[X_train['name'].isin(full)]
    extra['name'] = extra['name'].astype(str) + 'r2'
    extra['name'] = extra['name'].astype('category')
    X_train=pd.concat([X_train, extra], axis=0, ignore_index=True)
    
    Pred_data=pd.read_csv("Player_Prediction_set.csv").iloc[:,1:]
    

    Pred_data['Future_XG'] = Pred_data['Rolling_adjusted_XG']*Pred_data['played_XGC']
        
    Pred_data['Future_XGC'] = Pred_data['Rolling_adjusted_XGC']*Pred_data['played_XG']
    Pred_data['Future_XGA'] = Pred_data['Rolling_adjusted_XA']*Pred_data['played_XGC']
    Pred_data['XG_diff'] = Pred_data["rolling_XG"]-Pred_data['rolling_XG_historic']
    Pred_data['XA_diff'] = Pred_data["rolling_XA"]-Pred_data['rolling_XA_historic']
    Pred_data['Team'] = Pred_data['Team'].astype('category')
    Pred_data['name'] = Pred_data['name'].astype('category')
    Pred_data['position'] = Pred_data['position'].astype('category')
    Pred_data['gamepos'] = Pred_data['gamepos'].astype('category')
    Pred_data['Shot_Mean_difference'] = Pred_data['Shot_Mean_difference'].fillna(0)
    Pred_data['Threat_Mean_difference'] = Pred_data['Threat_Mean_difference'].fillna(0)
    Pred_data['Adjusted_XG_Mean_difference'] = Pred_data['Adjusted_XG_Mean_difference'].fillna(0)
    Pred_data['XG_Mean_difference'] = Pred_data['XG_Mean_difference'].clip(lower=-1, upper=2)
    Pred_data['XA_Mean_difference'] = Pred_data['XA_Mean_difference'].clip(lower=-1, upper=3)
    Pred_data.replace([np.inf, -np.inf], 1, inplace=True)

    X_test=Pred_data[test_columns].copy()
    
    print(X_train.columns)
    print(X_test.columns)
    X_test.columns = X_train.columns

    total=[]
    
    Y_train=X_train[[target_value]]
    Y_test=X_test[[target_value]]

    train = X_train.drop(columns=[target_value,'time',"name","Team","season"])
    test = X_test.drop(columns=['time'])

    dtrain = xgb.DMatrix(train, label=Y_train,enable_categorical=True)

    dtest = xgb.DMatrix(test, label=Y_test,enable_categorical=True)



    preds_list=test['name'].unique()
    train.to_csv("Debugg2.csv")
    model=XGB_Train(100,0.05,5,0.1,6,dtrain,target_value,train,Y_train )
    model25= XGB_Train_Quantile(100, 0.05, 5, 0.1, 6, dtrain, 0.25)
    model75  = XGB_Train_Quantile(100, 0.05, 5, 0.1, 6, dtrain, 0.75)
    model2=SVR(kernel='rbf', C=0.5, epsilon=0.1,gamma=0.1)
    #model2=xgb.XGBRegressor(objective='reg:squarederror', n_estimators=100, learning_rate=0.01, max_depth=5,min_child_weight=6)


    svr_train=train.drop(columns=['position'])
    svr_train=svr_train.fillna(0)
    scaler = StandardScaler()
    svr_train_scaled = scaler.fit_transform(svr_train)
    model2.fit(svr_train_scaled,Y_train)
    row2=[]
    actuals=[]
    df2=pd.read_csv("ML_training2.csv").iloc[:,1:]
    for i in range(len(preds_list)):
        player=[]
        player.append(preds_list[i])
        filtered_df = test[test['name'].isin(player)]
        Pred_data_filtered=Pred_data[Pred_data['name'].isin(player)]
        gws=Pred_data_filtered["GW"].values

        filtered_df = filtered_df.drop(columns=[target_value,'name',"Team","season"])

        for y in range(len(gws)):
            row_pred=[]
            row_pred.append(preds_list[i])
            gw=gws[y]
            fix_id = Pred_data_filtered["fix_id"].values[y]
            row=filtered_df.iloc[[y]] 
            dtest = xgb.DMatrix(row, label=[y],enable_categorical=True)
        
            if(position in ["GOALS2","Assist2"]):
                svr_test=row.drop(columns=['position'])
                svr_test=svr_test.fillna(0)
                svr_test_scaled = scaler.transform(svr_test) 
                y_pred = model2.predict(svr_test_scaled)
            
            else:
                y_pred = model.predict(dtest)

            if(target_value=="bonus"):
                row_pred.append(y_pred[0][0]*0+y_pred[0][1]*1+y_pred[0][2]*2+y_pred[0][3]*3)
            else:
                row_pred.append(y_pred[0])
            y25 = float(model25.predict(dtest)[0])
            y75 = float(model75.predict(dtest)[0])
            row_pred.append(filtered_df["position"].values[0])
            row_pred.append(gw)
            row_pred.append(fix_id)
            row_pred.append(row["opposition_xgc"].values[0])
            row_pred.append(y25)
            row_pred.append(y75)


            total.append(row_pred)

    column_list = ["Name", "pred", "position", "GW","fix_id","opp_stat","25","75" ]

    data_f=pd.DataFrame(total, columns=column_list)
    data_f.to_csv(f"XGB_{position}.csv", index=False)
    return data_f
    
def XGB(position,position2,column_list,predlength):
    if(position in ["GC","CBI","cards","Saves"]):
        return 0
    data,target_value,test_columns=XGB_Make_dataset(position,position2)
    pred=XGB_Make_Pred(data,target_value,position2,column_list,predlength,position,test_columns)
    return pred
def Generate_LSTM_preds(pred,column_list,predlength):
    import tensorflow as tf
    import torch

    if(pred in ["GC","Fantasy","bps","CBI","cards","Saves"]):
        return 0
    column_list = ["Name", "pred", "position", "GW","fix_id","opp_stat" ]

    time_df=pd.read_csv("ML_training2.csv").iloc[:,1:]
    
    df=time_df.copy()
    df["opposition_xg"] = df.apply(lambda row: row[22] if row[18] else row[20], axis=1)
    df["opposition_xgc"] = df.apply(lambda row: row[23] if row[18] else row[21], axis=1)

    if(pred=="GOALS"):
        time_cols=["name","Threat", "time","expected_goals", "opposition_xgc","minutes", "Own_Attacking_form", "rolling_Adjusted_XG_historic","Share_of_XG"]
        lagged_cols=[ "opposition_xgc","Threat","Share_of_XG"]
        aux_cols = ["minutes", "Own_Attacking_form", "rolling_Adjusted_XG_historic", "opposition_xgc","Share_of_XG"]

        target_col = "expected_goals"
        n_lags=13

        features=["opposition_xgc","Own_Attacking_form","XG_slope","rolling_shots",
                  "minutes","rolling_Threat2","rolling_XG_historic","Rolling_adjusted_XG_form","rolling_Adjusted_XG_historic"]
        features_test=["opposition_xgc","Own_Attacking_form","XG_slope","rolling_shots",
                  "minutes","rolling_Threat","rolling_XG_historic","Rolling_adjusted_XG_form","rolling_Adjusted_XG_historic"]
        model_path="DNN_XG.pt"
        

        model_path_time = "DNN_XG_3.keras"

    if(pred=="Assist"):
        time_cols=["name","creativity", "time","expected_assists", "opposition_xgc","minutes", "Own_Attacking_form", "rolling_Adjusted_XA_historic"]
        lagged_cols=["opposition_xgc","creativity"]
        aux_cols = ["minutes", "Own_Attacking_form", "rolling_Adjusted_XA_historic", "opposition_xgc"]
        target_col = "expected_assists"

        features=["opposition_xgc",
                   "Own_Attacking_form","Rolling_creativity2", "Rolling_adjusted_XA2","Cluster",
                   "rolling_XA_historic","minutes","rolling_key_passes","XA_slope"]
        features_test=["opposition_xgc",
                   "Own_Attacking_form","Rolling_creativity", "Rolling_adjusted_XA","Cluster",
                   "rolling_XA_historic","minutes","rolling_key_passes","XA_slope"]
        model_path="DNN_XA.pt"

        model_path_time = "DNN_XA_2.keras"
        n_lags=13



    train_df_time = df[time_cols].copy()

    lags_n=n_lags

    train_df_time = train_df_time.sort_values(["name", "time"])

    # make sure the two series are numeric
    for col in lagged_cols:
        train_df_time[col] = pd.to_numeric(train_df_time[col], errors="coerce")

    g = train_df_time.groupby("name", group_keys=False)

    # build lags/leads for k in [-1, 1..15] (skip k=0)
    new_cols = []
    for k in range(-1, lags_n):

        suffix = f"lead{abs(k)}" if k < 0 else f"lag{k+1}"
        for col in lagged_cols:
            out_col = f"{col}_{suffix}"
            train_df_time[out_col] = g[col].shift(k)  # k<0 = lead, k>0 = lag
            new_cols.append(out_col)

    # Option A (simple): set any NaNs from shifting to 0
    train_df_time[new_cols] = train_df_time[new_cols].fillna(0)
    lag_cols = (
        [f"{lagged_cols[0]}_lag{k+1}" for k in range(0, lags_n)] +
        [f"{lagged_cols[1]}_lag{k+1}" for k in range(0, lags_n)]
    )


    scaler_lags = StandardScaler().fit(train_df_time[lag_cols])
    scaler_aux  = StandardScaler().fit(train_df_time[aux_cols])


    new_data=pd.read_csv("Player_Prediction_set.csv")
    new_data["opposition_xgc"] = new_data["played_XGC"].values

    train_df_now = df.copy()
    DNN_scaler_data=train_df_now[features]
    DNN_scaler = StandardScaler().fit(DNN_scaler_data)


    import numpy as np
    from sklearn.metrics import mean_squared_error
    # config
    names1 = new_data["name"].unique()
    # choose a time column for sorting
    time_col = 'kickoff_time' if 'kickoff_time' in train_df_time.columns else ('time' if 'time' in train_df_time.columns else ('GW' if 'GW' in train_df_time.columns else None))

    errors = []
    try:
        DNN_model = torch.load(model_path, map_location=torch.device('cpu'))
    except:
        input_dim = len(features)  # or features_test if needed
        DNN_model = DeepNN(input_dim)
        DNN_model.load_state_dict(torch.load(model_path, map_location=torch.device('cpu')))
    DNN_model.eval()
    total_preds=[]
    for name in names1:
        print(name)
        # pick rows for this player
        new_player_data=new_data.loc[new_data['name'] == name].copy()

        new_player_pred_data=new_player_data[aux_cols]   
        player_df = train_df_time.loc[train_df_time['name'] == name].copy()
        if(len(player_df)<5):
            if(name=='Ismaïla_Sarr' and pred=="GOALS" ):
                new_player_pred_data.to_csv("Sarr_debug.csv")
            test_data=new_player_data[features_test].copy()
            test_data.columns = DNN_scaler_data.columns
            preds=[]
            for g in range(len(test_data)):
                row=test_data.iloc[[g]]
                row2=new_player_data.iloc[[g]]
                val_series_scaled = DNN_scaler.transform(row)
                X_val_tensor = torch.tensor(val_series_scaled, dtype=torch.float32)
                with torch.no_grad():
                    predictions = DNN_model(X_val_tensor).numpy().flatten()
                preds.append(predictions[0])

        else:
            one_player_df=player_df.tail(1)
            row=one_player_df[lag_cols].to_numpy() 
            new_player_pred_data.loc[:, lag_cols] = np.repeat(row, len(new_player_pred_data), axis=0)


            if(name=='Ismaïla_Sarr' and pred=="GOALS" ):
                new_player_pred_data.to_csv("Sarr_debug.csv")
            elif(name=='Maxence_Lacroix' and pred=="GOALS"):
                new_player_pred_data.to_csv("Lacroix_debug.csv")
            # take last N rows
            Xl = new_player_pred_data[lag_cols].fillna(-1).values.astype(np.float32)
            Xa = new_player_pred_data[aux_cols].fillna(-1).values.astype(np.float32)
            y_true = [0]*len(new_player_pred_data)
            # scale using the SAME scalers from training
            Xl_s = scaler_lags.transform(Xl)
            Xa_s = scaler_aux.transform(Xa)

            time_model= tf.keras.models.load_model(model_path_time)
            
            outs = time_model.predict([Xl_s, Xa_s], verbose=0)


            if isinstance(outs, (list, tuple)) and len(outs) == 2:
                p_hat, mu_hat = outs
                preds = (p_hat.ravel() * mu_hat.ravel())
            else:
                preds = outs.ravel()

        for j in range(len(preds)):
            pred_list=[]
            pred_list.append(name)
            pred_list.append(preds[j])
            pred_list.append(new_player_data["position"].values[0])
            pred_list.append(new_player_data["GW"].values[j])
            pred_list.append(new_player_data["fix_id"].values[j])
            pred_list.append(new_player_data["played_XGC"].values[j])

            total_preds.append(pred_list)

    pred_all_players=pd.DataFrame(total_preds,columns=column_list)

    pred_all_players.to_csv(f"DNN_{pred}.csv")
    
    
import numpy as np
import pandas as pd

def CLUSTER_preds(pred_variable):
    path="Player_Prediction_set.csv"
    # map the request to the dynamic column prefix + fallback column
    metric_map = {
        "GOALS":  ("XG",  "XG_historic"),
        "Assist": ("XA",  "XA_historic"),
        "bps":    ("BPS", "bps_historic"),
    }
    if pred_variable not in metric_map:
        return 0

    metric, fallback_col = metric_map[pred_variable]

    data = pd.read_csv(path)
    # be safe on dtypes
    for col in ["GW", "opposition_xgc"]:
        if col in data.columns:
            data[col] = pd.to_numeric(data[col], errors="coerce")

    all_rows = []

    # work per player, sorted by GW (or date if you prefer)
    for name, df in data.groupby("name"):
        df = df.sort_values("GW").reset_index(drop=True)

        for idx, row in df.iterrows():
            cluster = str(row.get("Cluster", "")).strip()
            # if your column uses underscores in the cluster name, normalize:
            cluster_key = cluster.replace(" ", "_")

            col_name = f"{metric}_vs_{cluster_key}"  # e.g., XG_vs_finisher

            # get the cluster-specific value if that column exists
            val = np.nan
            if col_name in df.columns:
                val = row[col_name]

            # fallback if missing/zero
            if pd.isna(val) or float(val) == 0.0:
                if fallback_col in df.columns:
                    val = row.get(fallback_col, 0.0)
                else:
                    val = 0.0

            out = [
                name,
                int(row["GW"]) if not pd.isna(row.get("GW")) else np.nan,
                int(row["fix_id"]) if not pd.isna(row.get("fix_id")) else np.nan,
                float(val) if not pd.isna(val) else 0.0,
                row.get("position", ""),
                # include an opponent stat if useful (or drop this)
                float(row["opposition_xgc"]) if "opposition_xgc" in row and not pd.isna(row["opposition_xgc"]) else np.nan,
            ]
            all_rows.append(out)

    out_df = pd.DataFrame(all_rows, columns=["Name", "GW", "fix_id", "pred", "position", "opp_stat"])
    out_path = f"CLUSTER_{pred_variable}.csv"
    out_df.to_csv(out_path, index=False)


import pandas as pd

def normalize_player_gws(
    df: pd.DataFrame,
    gws,
    summed_metrics,
    first_metrics=None,
    key_cols=("name", "GW"),
):

    df = df.copy()

    # --- Normalize GW type ---
    df["GW"] = pd.to_numeric(df["GW"], errors="coerce").astype("Int64")
    gws = list(map(int, list(gws)))

    # --- Decide which columns are "first" ---
    if first_metrics is None:
        first_metrics = [c for c in df.columns if c not in set(key_cols) | set(summed_metrics)]

    # --- 1) Collapse to 1 row per (name, GW) with mixed aggregation ---
    agg = {c: "sum" for c in summed_metrics}
    agg.update({c: "first" for c in first_metrics})

    collapsed = (
        df.groupby(list(key_cols), as_index=False, dropna=False)
          .agg(agg)
    )

    # --- 2) Ensure 1 row per (name, GW) for every GW in gws ---
    names = collapsed["name"].unique()
    full_index = pd.MultiIndex.from_product([names, gws], names=["name", "GW"])

    expanded = (
        collapsed.set_index(["name", "GW"])
                 .reindex(full_index)
                 .reset_index()
    )

    # For rows we added (missing), summed metrics should be 0
    for c in summed_metrics:
        expanded[c] = expanded[c].fillna(0)

    # For "first" columns (e.g., position), fill from the player's existing values
    # This assumes these columns are constant per player across GWs (typical for position, ids, etc.)
    for c in first_metrics:
        expanded[c] = expanded.groupby("name")[c].ffill().bfill()

    return expanded




def load_stat_simulation_predictions(players, simulation_dir=None):
    """Map Generate_StatFullSimulator outputs to the existing prediction/blend columns.

    Use the saved sample STD, not a standard deviation across player averages.
    Total_goals includes penalties; Bonus is awarded points, not raw BPS.
    GC_penalty already includes the recipe's minute weighting.
    """
    simulation_dir = Path(simulation_dir) if simulation_dir is not None else Path(__file__).resolve().parent
    averages = pd.read_csv(simulation_dir / "Stat_simulator_Players_Avg2.csv")
    keys = ["name", "team_code", "fix_id"]
    renamed = {
        "Total_goals": "goals", "Assist": "assists", "Defcon": "defcon",
        "defcon hit": "defcon_prob", "Bonus": "calculated_BPS",
        "Fantasy_poeng": "Fantasy_points", "Clean Sheet": "Clean_sheets",
        "saves": "Saves", "save_points": "Save_Points",
        "Defcon_GE10": "defcon_ge_10_rate", "Defcon_GE12": "defcon_ge_12_rate",
    }
    required = keys + ["GW", "position", "average_minutes", "Goal_scored", "Penalty Scored",
                       "GC_penalty", "STD_Fantasy_points", "n_simulations", *renamed]
    missing = sorted(set(required) - set(averages.columns))
    if missing:
        raise ValueError(f"New simulator player summary is missing columns: {missing}")
    if averages.empty or averages[keys].isna().any().any() or averages.duplicated(keys).any():
        raise ValueError("New simulator player summary has empty, missing or duplicate player/fixture keys")
    numeric = [c for c in required if c not in ["name", "position"]]
    averages[numeric] = averages[numeric].apply(pd.to_numeric, errors="coerce")
    if not np.isfinite(averages[numeric].to_numpy(float)).all():
        raise ValueError("New simulator player summary contains missing/non-finite statistics")
    rates = ["Defcon_GE10", "Defcon_GE12", "defcon hit", "Clean Sheet"]
    if not averages[rates].apply(lambda x: x.between(0, 1)).all().all():
        raise ValueError("Simulator probabilities must be proportions between zero and one")
    if (averages.Defcon_GE12 > averages.Defcon_GE10 + 1e-12).any():
        raise ValueError("DEFCON >=12 probability cannot exceed DEFCON >=10")
    if (averages.STD_Fantasy_points < 0).any() or (averages.n_simulations < 2).any():
        raise ValueError("Invalid simulator sample standard deviation or simulation count")
    if not np.allclose(averages.Total_goals, averages.Goal_scored + averages["Penalty Scored"], atol=1e-12):
        raise ValueError("Simulator total goals do not equal open-play plus penalty goals")
    positions = averages.position.replace({"GK": "GKP"})
    if not positions.isin(POINTS_RULES).all():
        raise ValueError("Unknown simulator player position")
    expected_hit = np.select(
        [positions.eq("DEF"), positions.isin(["MID", "FWD"])],
        [averages.Defcon_GE10, averages.Defcon_GE12], default=0.0)
    if not np.allclose(averages["defcon hit"], expected_hit, atol=1e-12):
        raise ValueError("Simulator DEFCON hit rates disagree with position thresholds")

    # Reject stale or mismatched outputs rather than silently replacing predictions with zeros.
    expected = players.rename(columns={"Team": "team_code"})[keys + ["GW", "position", "average_minutes"]].copy()
    expected["position"] = expected.position.replace({"GK": "GKP"})
    if expected[keys].isna().any().any() or expected.duplicated(keys).any():
        raise ValueError("Player predictions contain missing or duplicate player/fixture keys")
    coverage = expected.merge(averages[keys + ["GW", "position", "average_minutes"]],
                              on=keys, how="outer", validate="one_to_one", suffixes=("_input", "_sim"))
    if coverage.GW_sim.isna().any() or not np.array_equal(coverage.GW_input, coverage.GW_sim):
        raise ValueError("New simulation does not cover the current player fixtures/GWs; run Generate_StatFullSimulator.py")
    if not coverage.position_input.eq(coverage.position_sim.replace({"GK": "GKP"})).all() or not np.allclose(
            coverage.average_minutes_input.fillna(0), coverage.average_minutes_sim, atol=1e-8):
        raise ValueError("Simulator player positions/minutes differ from current predictions; rerun simulator")

    # These are team event probabilities, not thresholds applied to mean goals conceded.
    team_columns = ["fix_id", "GW", "simulering", "Team_A_code", "Team_B_code", "A_goals", "B_goals"]
    teams = pd.read_csv(simulation_dir / "Stat_simulator_Teams2.csv", usecols=team_columns)
    if teams.empty or teams.duplicated(["fix_id", "simulering"]).any() or not np.isfinite(teams.to_numpy(float)).all():
        raise ValueError("Invalid or duplicate team simulation outcomes")
    team_rates = []
    for side, opponent in [("A", "B"), ("B", "A")]:
        conceded = teams[f"{opponent}_goals"]
        events = teams[["fix_id", "GW", f"Team_{side}_code"]].rename(columns={f"Team_{side}_code": "team_code"})
        events["_team_cs"] = conceded.eq(0).astype(float)
        events["Over_2"] = conceded.ge(2).astype(float)
        events["Over_4"] = conceded.ge(4).astype(float)
        events["_team_n"] = 1
        team_rates.append(events)
    team_rates = pd.concat(team_rates).groupby(["fix_id", "GW", "team_code"], as_index=False).agg(
        _team_cs=("_team_cs", "mean"), Over_2=("Over_2", "mean"),
        Over_4=("Over_4", "mean"), _team_n=("_team_n", "sum"))
    averages = averages.merge(team_rates, on=["fix_id", "GW", "team_code"], how="left", validate="many_to_one")
    if not np.array_equal(averages.n_simulations, averages._team_n) or not np.allclose(
            averages["Clean Sheet"], averages._team_cs, atol=1e-12):
        raise ValueError("Player and team simulator outputs disagree on sample counts/clean sheets")
    result = averages.rename(columns=renamed)[keys + ["GW", *renamed.values(),
        "GC_penalty", "STD_Fantasy_points", "Over_2", "Over_4"]].copy()
    std_min, std_max = result.STD_Fantasy_points.min(), result.STD_Fantasy_points.max()
    result["STD_MINMAX"] = ((result.STD_Fantasy_points - std_min) / (std_max - std_min)
                            if std_max > std_min else 0.0)
    return result.sort_values(["fix_id", "name"]).reset_index(drop=True)


def Generate_point_predictions(GW_list):
    players=pd.read_csv("Player_Prediction_set.csv").iloc[:,1:]
    unique_players=players["name"].unique()
    # Gamle XGB-filer hadde vekt 0 eller ingen lesere etter sammenslåing.
    # xgb_goals = Get_rows("XGB", "GOALS")
    stat_goals = Get_rows("STAT", "GOALS")

    # xgb_assist = Get_rows("XGB", "Assist")
    stat_assist = Get_rows("STAT", "Assist")

    # xgb_bps = Get_rows("XGB", "bps")
    stat_bps = Get_rows("STAT", "bps")


    stat_GC = Get_rows("STAT", "GC")

    # xgb_fantasy= Get_rows("XGB", "Fantasy")
    
    stat_cbi= Get_rows("STAT", "CBI")
    
    stat_card= Get_rows("STAT", "cards")
    
    # Redningspoengene kommer fra den statistiske simulatoren via Saves_preds.csv.
    # stat_saves=Get_rows("STAT", "Saves")
    
    
    # sim og sim2 ble aldri brukt i poengformlene. sim3 brukes fortsatt.
    # simulation=pd.read_csv("SImulator/simtest_player_outcomes_upcoming.csv").sort_values(by=["event", "fixture_code"])
    # simulation2=pd.read_csv("SImulator/Full_simulator_player.csv").sort_values(by=["gameweek", "fixture_code"])
    minutes_simulation=pd.read_csv("SImulator/MinutesSimulator_player_predictions.csv").sort_values(by=["event", "fix_id"])
    
    stat_simulation = load_stat_simulation_predictions(players)

    # stat_simulation.to_csv(
    #     "Stat_simulator_Players_Agg.csv",
    #     index=False
    # )

    # Bonus beregnes fra simulatorene og STAT_bps. expected_bonus ble aldri kalt.
    # from sklearn.linear_model import LogisticRegression
    # from sklearn.utils.class_weight import compute_class_weight
    # import numpy as np

    # bpsdf = pd.read_csv("testML4.csv")[["bonus", "bps"]].dropna()
    # X = bpsdf[["bps"]]
    # y = bpsdf["bonus"].astype(int)
    # classes = np.sort(y.unique())

    # balanced_weights = compute_class_weight(
    #     class_weight="balanced",
    #     classes=classes,
    #     y=y
    # )

    # 0.0 = ingen balansering
    # 1.0 = full "balanced"
    # balance_strength = 0.4

    # class_weights = {
    #     cls: 1 + balance_strength * (w - 1)
    #     for cls, w in zip(classes, balanced_weights)
    # }
    # model = LogisticRegression(
    #     solver="lbfgs",
    #     max_iter=2000,
    #     class_weight=class_weights
    # )
    # model.fit(X, y)

    # def expected_bonus(bps):
    #     bps_series = pd.Series(bps, dtype="float64")
    #     valid_mask = (
    #         bps_series.notna()
    #         & np.isfinite(bps_series)
    #     )
    #     result = pd.Series(
    #         np.nan,
    #         index=bps_series.index,
    #         dtype="float64"
    #     )
    #     if valid_mask.any():
    #         prediction_df = pd.DataFrame({
    #             "bps": bps_series.loc[valid_mask].to_numpy()
    #         })
    #         probabilities = model.predict_proba(prediction_df)
    #         result.loc[valid_mask] = (
    #             probabilities @ model.classes_.astype(float)
    #         )
    #     if np.isscalar(bps):
    #         return float(result.iloc[0])
    #     return result.to_numpy()

    

    
    full_df=pd.DataFrame()
    for j in range(len(unique_players)):
        player=unique_players[j]
        player_data=players[players["name"]==player].sort_values(by=["GW", "fix_id", "played_XGC"]).copy()
        position=player_data["position"].values[0]
        # model_list=["STAT", "DNN", "XGB"]
        # positions=["GOALS", "Assist","GC","bps","Fantasy"]

        merge_keys = ["Name", "GW", "fix_id"]
        player_base = player_data.rename(columns={"name": "Name"})[["Name", "GW", "fix_id"]].copy()
        player_base["GW"] = pd.to_numeric(player_base["GW"], errors="coerce")
        player_base["fix_id"] = pd.to_numeric(player_base["fix_id"], errors="coerce")

        def _prepare_source(df_src, pred_col_name):
            if df_src.empty:
                return pd.DataFrame(columns=merge_keys + [pred_col_name])
            src = df_src.copy()
            if "Name" not in src.columns and "player_name" in src.columns:
                src["Name"] = src["player_name"]
            if "Name" not in src.columns and "name" in src.columns:
                src["Name"] = src["name"]
            if "GW" not in src.columns and "event" in src.columns:
                src["GW"] = src["event"]
            if "GW" not in src.columns and "gameweek" in src.columns:
                src["GW"] = src["gameweek"]
            if "fix_id" not in src.columns and "fixture_code" in src.columns:
                src["fix_id"] = src["fixture_code"]
            if not all(key in src.columns for key in merge_keys):
                return pd.DataFrame(columns=merge_keys + [pred_col_name])
            src["GW"] = pd.to_numeric(src["GW"], errors="coerce")
            src["fix_id"] = pd.to_numeric(src["fix_id"], errors="coerce")
            keep_cols = [c for c in merge_keys if c in src.columns] + [pred_col_name]
            if pred_col_name not in src.columns:
                return pd.DataFrame(columns=merge_keys + [pred_col_name])
            src = src[keep_cols].copy()
            src = src.drop_duplicates(subset=merge_keys, keep="last")
            return src

        player_preds = player_base.copy()
        # player_preds = player_preds.merge(_prepare_source(xgb_goals[xgb_goals["Name"]==player], "pred").rename(columns={"pred": "xgb_goals_pred"}), on=merge_keys, how="left")
        # player_preds = player_preds.merge(_prepare_source(xgb_goals[xgb_goals["Name"]==player], "25").rename(columns={"25": "xgb_goals_25"}), on=merge_keys, how="left")
        # player_preds = player_preds.merge(_prepare_source(xgb_goals[xgb_goals["Name"]==player], "75").rename(columns={"75": "xgb_goals_75"}), on=merge_keys, how="left")
        player_preds = player_preds.merge(_prepare_source(stat_goals[stat_goals["Name"]==player], "pred").rename(columns={"pred": "stat_goals_pred"}), on=merge_keys, how="left")

        # player_preds = player_preds.merge(_prepare_source(xgb_assist[xgb_assist["Name"]==player], "25").rename(columns={"25": "xgb_assist_25"}), on=merge_keys, how="left")
        # player_preds = player_preds.merge(_prepare_source(xgb_assist[xgb_assist["Name"]==player], "75").rename(columns={"75": "xgb_assist_75"}), on=merge_keys, how="left")
        player_preds = player_preds.merge(_prepare_source(stat_assist[stat_assist["Name"]==player], "pred").rename(columns={"pred": "stat_assist_pred"}), on=merge_keys, how="left")

        player_preds = player_preds.merge(_prepare_source(stat_GC[stat_GC["Name"]==player], "pred").rename(columns={"pred": "stat_gc_pred"}), on=merge_keys, how="left")
        # player_preds = player_preds.merge(_prepare_source(xgb_fantasy[xgb_fantasy["Name"]==player], "pred").rename(columns={"pred": "xgb_fantasy_pred"}), on=merge_keys, how="left")
        player_preds = player_preds.merge(_prepare_source(stat_cbi[stat_cbi["Name"]==player], "pred").rename(columns={"pred": "stat_cbi_pred"}), on=merge_keys, how="left")
        player_preds = player_preds.merge(_prepare_source(stat_card[stat_card["Name"]==player], "pred").rename(columns={"pred": "stat_card_pred"}), on=merge_keys, how="left")
        # player_preds = player_preds.merge(_prepare_source(stat_saves[stat_saves["Name"]==player], "pred").rename(columns={"pred": "stat_saves_pred"}), on=merge_keys, how="left")
        player_preds = player_preds.merge(_prepare_source(stat_bps[stat_bps["Name"]==player], "pred").rename(columns={"pred": "stat_bps"}), on=merge_keys, how="left")


        # player_preds = player_preds.merge(
        #     _prepare_source(simulation[simulation["player_name"]==player], "expected_goals").rename(columns={"expected_goals": "sim_goals_pred"}),
        #     on=merge_keys,
        #     how="left",
        # )
        # player_preds = player_preds.merge(
        #     _prepare_source(simulation[simulation["player_name"]==player], "expected_assists").rename(columns={"expected_assists": "sim_assists_pred"}),
        #     on=merge_keys,
        #     how="left",
        # )
        # player_preds = player_preds.merge(
        #     _prepare_source(simulation2[simulation2["player_name"]==player], "pred_goals").rename(columns={"pred_goals": "sim2_goals_pred"}),
        #     on=merge_keys,
        #     how="left",
        # )
        # player_preds = player_preds.merge(
        #     _prepare_source(simulation2[simulation2["player_name"]==player], "pred_assists").rename(columns={"pred_assists": "sim2_assists_pred"}),
        #     on=merge_keys,
        #     how="left",
        # )
        # player_preds = player_preds.merge(
        #     _prepare_source(simulation2[simulation2["player_name"]==player], "pred_bonus_points").rename(columns={"pred_bonus_points": "sim2_bonus_pred"}),
        #     on=merge_keys,
        #     how="left",
        # )
        
        
        player_preds = player_preds.merge(
            _prepare_source(minutes_simulation[minutes_simulation["name"]==player], "avg_goal").rename(columns={"avg_goal": "sim3_goals_pred"}),
            on=merge_keys,
            how="left",
        )
        player_preds = player_preds.merge(
            _prepare_source(minutes_simulation[minutes_simulation["name"]==player], "avg_assist").rename(columns={"avg_assist": "sim3_assists_pred"}),
            on=merge_keys,
            how="left",
        )
        player_preds = player_preds.merge(
            _prepare_source(minutes_simulation[minutes_simulation["name"]==player], "avg_bonus_points").rename(columns={"avg_bonus_points": "sim3_bonus_pred"}),
            on=merge_keys,
            how="left",
        )
        
        player_preds = player_preds.merge(
            _prepare_source(stat_simulation[stat_simulation["name"]==player], "goals").rename(columns={"goals": "stat_sim_goals"}),
            on=merge_keys,
            how="left",
        )
        player_preds = player_preds.merge(
            _prepare_source(stat_simulation[stat_simulation["name"]==player], "assists").rename(columns={"assists": "stat_sim_assist"}),
            on=merge_keys,
            how="left",
        )
        # player_preds = player_preds.merge(
        #     _prepare_source(stat_simulation[stat_simulation["name"]==player], "defcon_prob").rename(columns={"defcon_prob": "stat_sim_defcon_prob"}),
        #     on=merge_keys,
        #     how="left",
        # )
        player_preds = player_preds.merge(
            _prepare_source(stat_simulation[stat_simulation["name"]==player], "defcon_ge_10_rate").rename(columns={"defcon_ge_10_rate": "stat_sim_defcon_ge_10_rate"}),
            on=merge_keys,
            how="left",
        )
        player_preds = player_preds.merge(
            _prepare_source(stat_simulation[stat_simulation["name"]==player], "defcon_ge_12_rate").rename(columns={"defcon_ge_12_rate": "stat_sim_defcon_ge_12_rate"}),
            on=merge_keys,
            how="left",
        )
        player_preds = player_preds.merge(
            _prepare_source(stat_simulation[stat_simulation["name"]==player], "calculated_BPS").rename(columns={"calculated_BPS": "stat_sim_calculated_BPS"}),
            on=merge_keys,
            how="left",
        )
        
        player_preds = player_preds.merge(
            _prepare_source(stat_simulation[stat_simulation["name"]==player], "GC_penalty").rename(columns={"GC_penalty": "stat_sim_GC_penalty"}),
            on=merge_keys,
            how="left",
        )
        player_preds = player_preds.merge(
            _prepare_source(stat_simulation[stat_simulation["name"]==player], "Fantasy_points").rename(columns={"Fantasy_points": "stat_sim_Fantasy_points"}),
            on=merge_keys,
            how="left",
        )
        player_preds = player_preds.merge(
            _prepare_source(stat_simulation[stat_simulation["name"]==player], "Clean_sheets").rename(columns={"Clean_sheets": "stat_sim_Clean_sheets"}),
            on=merge_keys,
            how="left",
        )
        # player_preds = player_preds.merge(
        #     _prepare_source(stat_simulation[stat_simulation["name"]==player], "Over_2").rename(columns={"Over_2": "stat_sim_Over_2"}),
        #     on=merge_keys,
        #     how="left",
        # )
        player_preds = player_preds.merge(
            _prepare_source(stat_simulation[stat_simulation["name"]==player], "STD_MINMAX").rename(columns={"STD_MINMAX": "stat_sim_STD_MINMAX"}),
            on=merge_keys,
            how="left",
        )
        player_preds = player_preds.merge(
            _prepare_source(stat_simulation[stat_simulation["name"]==player], "STD_Fantasy_points").rename(columns={"STD_Fantasy_points": "stat_sim_STD_Fantasy_points"}),
            on=merge_keys,
            how="left",
        )
        player_preds = player_preds.merge(
            _prepare_source(stat_simulation[stat_simulation["name"]==player], "Save_Points").rename(columns={"Save_Points": "stat_sim_Save_Points"}),
            on=merge_keys,
            how="left",
        )          

        

        overscore=max(0.9,player_data["Average_Overscore"].values[0])
        overscore=min(1.1,overscore)

        # overassist=max(0.9,player_data["Average_OverAssist"].values[0])
        # overassist=min(1.1,overassist)
        
        # historic_xg=player_data["rolling_XG_historic"].values[0]
        # historic_Assist=player_data["rolling_Assist_historic"].values[-1]
        
        # cbi_hit_rate=player_data["defcon_avg_hit_rate"].values[-1]


        player_preds = player_preds.fillna(0)
        player_preds["Goal_pred"] = (
            (
                # (player_preds["xgb_goals_75"] * 0.5 + 0.5 * player_preds["xgb_goals_25"]) * 0.0
                player_preds["sim3_goals_pred"] * 0.2
                + player_preds["stat_sim_goals"] * 0.3
                + player_preds["stat_goals_pred"] * 0.5
            ) * overscore
        )

        player_preds["Assist_pred"] = (
            (
                # (player_preds["xgb_assist_75"] * 0.5 + 0.5 * player_preds["xgb_assist_25"]) * 0.0
                player_preds["sim3_assists_pred"] * 0.2
                + player_preds["stat_sim_assist"] * 0.3
                + player_preds["stat_assist_pred"] * 0.5
                # + historic_Assist * 0
            ) 
        )
        player_preds["Bonus_pred2"] = player_preds["stat_sim_calculated_BPS"]*0.8+player_preds["sim3_bonus_pred"]*0.2
        player_preds["Bonus_pred"] = player_preds["stat_bps"]
        player_preds["GC_pred"] = player_preds["stat_gc_pred"]*0.7+0.3*player_preds["stat_sim_Clean_sheets"]
        player_preds["Fantasy_pred"] = player_preds["stat_sim_Fantasy_points"]
        player_preds["CBI_pred"] = player_preds["stat_cbi_pred"]
        player_preds["Card_pred"] = player_preds["stat_card_pred"]
        player_preds["Save_pred"] = player_preds["stat_sim_Save_Points"]
        player_preds["GC_Penalty"]=player_preds["stat_sim_GC_penalty"]
        player_preds["Defcon_GE10"]=player_preds["stat_sim_defcon_ge_10_rate"]
        player_preds["Defcon_GE12"]=player_preds["stat_sim_defcon_ge_12_rate"]
        player_preds["STD_Index"]=player_preds["stat_sim_STD_MINMAX"]
        player_preds["STD_Fantasy_points"]=player_preds["stat_sim_STD_Fantasy_points"]

        columns_to_include=["name","position", "GW","fix_id","Rolling_adjusted_BPS", "Rolling_adjusted_XG", "Rolling_adjusted_XA","played_XGC","average_minutes","fix_percentage"]
             
        New_dataset=player_data[columns_to_include].copy()
        numeric_group_cols = [
            "Rolling_adjusted_BPS",
            "Rolling_adjusted_XG",
            "Rolling_adjusted_XA",
            "played_XGC",
            "average_minutes",
            "fix_percentage",
        ]
        for col in numeric_group_cols:
            New_dataset[col] = pd.to_numeric(New_dataset[col], errors="coerce").fillna(0.0)
        New_dataset["position"] = New_dataset["position"].fillna("UNK")
        New_dataset = New_dataset.merge(
            player_preds[["Name", "GW", "fix_id", "Goal_pred", "Assist_pred", "Bonus_pred","Bonus_pred2", "GC_pred", "Fantasy_pred", "CBI_pred", "Card_pred", "Save_pred","GC_Penalty","Defcon_GE10","Defcon_GE12", "STD_Index", "STD_Fantasy_points"]],
            left_on=["name", "GW", "fix_id"],
            right_on=["Name", "GW", "fix_id"],
            how="left",
        ).drop(columns=["Name"])
        pred_fill_cols = ["Goal_pred", "Assist_pred", "Bonus_pred", "Bonus_pred2","GC_pred", "Fantasy_pred", "CBI_pred", "Card_pred", "Save_pred","GC_Penalty","Defcon_GE10","Defcon_GE12",]
        New_dataset[pred_fill_cols] = New_dataset[pred_fill_cols].fillna(0)

        

        sum_cols = [
            "Goal_pred", "Assist_pred", "Bonus_pred", "Bonus_pred2",
            "GC_pred", "Fantasy_pred", "CBI_pred", "Card_pred",
            "Save_pred", "GC_Penalty", "Defcon_GE10", "Defcon_GE12"
        ]
        
        summary_dataset = New_dataset.groupby(
            columns_to_include,
            dropna=False,
            as_index=False
        ).agg({
            **{col: "sum" for col in sum_cols},
            "STD_Index": "mean",
            "STD_Fantasy_points": "mean"
        })
        summary_dataset["Average_Overscore"]=player_data["Average_Overscore"].values[0]
        summary_dataset["Point_STD"]=player_data["TP_std_20"].values[0]
        summary_dataset = summary_dataset.fillna(0)
        # Gammel feilsøking for én spiller.
        # if(New_dataset["name"].values[0]=='Matheus_Santos Carneiro da Cunha'):
            # summary_dataset.to_csv("debug2.csv")
            # New_dataset.to_csv("debug1.csv")
        prediction_mins = summary_dataset["average_minutes"].astype(float)

        z60 = -3.045855 + 0.056203 * prediction_mins
        likelihood_of_60 = 1 / (1 + np.exp(-z60))

        # Begge sigmoidene gir positive poeng ved 0 minutter. Dette går videre til Model_Optimizer.csv.
        z0 = -1.855427 + 0.056741 * prediction_mins
        likelihood_of_0 = 1 / (1 + np.exp(-z0))
            
        if(position=="FWD"):
            summary_dataset["CBI_pred"] = summary_dataset["CBI_pred"]*0.3 + summary_dataset["Defcon_GE12"]*0.7
            summary_dataset["Bonus_pred"]=summary_dataset["Bonus_pred2"]*0.8+0.2*0.035*(
                summary_dataset["Bonus_pred"]+
                summary_dataset["Goal_pred"]*POSITION_EVENT_BONUS[position]["goal"]+
                summary_dataset["Assist_pred"]*POSITION_EVENT_BONUS[position]["assist"]
                )
            summary_dataset["Points_prediction"]=((1*likelihood_of_60+1*likelihood_of_0)+summary_dataset["Goal_pred"]*POINTS_RULES[position]["goal"]
                                                  +summary_dataset["Assist_pred"]*POINTS_RULES[position]["assist"]
                                                  +summary_dataset["Bonus_pred"]
                                                  -summary_dataset["Card_pred"] )+summary_dataset["CBI_pred"]*2
            
            summary_dataset["Risk_share"]=(summary_dataset["STD_Index"])
        elif(position=="MID"):
            summary_dataset["CBI_pred"] = summary_dataset["CBI_pred"]*0.3 + summary_dataset["Defcon_GE12"]*0.7
            summary_dataset["Bonus_pred"]=summary_dataset["Bonus_pred2"]*0.8+0.2*0.035*(
                summary_dataset["Bonus_pred"]+
                summary_dataset["Goal_pred"]*POSITION_EVENT_BONUS[position]["goal"]+
                summary_dataset["Assist_pred"]*POSITION_EVENT_BONUS[position]["assist"]
                )
            summary_dataset["Points_prediction"]=((1*likelihood_of_60+1*likelihood_of_0)+summary_dataset["Goal_pred"]*POINTS_RULES[position]["goal"]
                                                  +summary_dataset["Assist_pred"]*POINTS_RULES[position]["assist"]
                                                  +summary_dataset["Bonus_pred"]
                                                  +summary_dataset["GC_pred"]*POINTS_RULES[position]["cs"]*likelihood_of_60
                                                  -summary_dataset["Card_pred"])+summary_dataset["CBI_pred"]*2

            summary_dataset["Risk_share"]=(summary_dataset["STD_Index"])
            
        elif(position=="GKP"):
            summary_dataset["CBI_pred"] = 0.0
            summary_dataset["Bonus_pred"]=summary_dataset["Bonus_pred2"]*0.8+0.2*0.035*(
                summary_dataset["Bonus_pred"]+
                summary_dataset["Goal_pred"]*POSITION_EVENT_BONUS[position]["goal"]+
                summary_dataset["Assist_pred"]*POSITION_EVENT_BONUS[position]["assist"]+
                summary_dataset["GC_pred"]*POSITION_EVENT_BONUS[position]["cs"]*likelihood_of_60
                )
            summary_dataset["Points_prediction"]=((1*likelihood_of_60+1*likelihood_of_0)
                                                  +summary_dataset["Save_pred"]
                                                  -summary_dataset["GC_Penalty"]
                                                  +summary_dataset["GC_pred"]*POINTS_RULES[position]["cs"]*likelihood_of_60
                                                  +summary_dataset["Bonus_pred"]
                                                  -summary_dataset["Card_pred"] )

            summary_dataset["Risk_share"]=(summary_dataset["STD_Index"])

        else:
            summary_dataset["CBI_pred"] = summary_dataset["CBI_pred"]*0.3 + summary_dataset["Defcon_GE10"]*0.7
            summary_dataset["Bonus_pred"]=summary_dataset["Bonus_pred2"]*0.8+0.2*0.035*(
                summary_dataset["Bonus_pred"]+
                summary_dataset["Goal_pred"]*POSITION_EVENT_BONUS[position]["goal"]+
                summary_dataset["Assist_pred"]*POSITION_EVENT_BONUS[position]["assist"]+
                summary_dataset["GC_pred"]*POSITION_EVENT_BONUS[position]["cs"]*likelihood_of_60
                
                )
            
            # POINTS_RULES[position]["goal"]
            

    
            summary_dataset["Points_prediction"]=((1*likelihood_of_60+1*likelihood_of_0)+summary_dataset["Goal_pred"]*POINTS_RULES[position]["goal"]
                                                  +summary_dataset["Assist_pred"]*POINTS_RULES[position]["assist"]
                                                  +summary_dataset["Bonus_pred"]
                                                  +summary_dataset["GC_pred"]*POINTS_RULES[position]["cs"]*likelihood_of_60
                                                  -summary_dataset["GC_Penalty"]
                                                  -summary_dataset["Card_pred"])+summary_dataset["CBI_pred"]*2
            summary_dataset["Risk_share"]=(summary_dataset["STD_Index"])
     
        
        
        full_df=pd.concat([full_df, summary_dataset], axis=0, ignore_index=True)
        

    summed_metrics = ["Goal_pred", "Assist_pred", "Bonus_pred", "GC_pred", "Fantasy_pred", "CBI_pred","Card_pred","GC_Penalty","Points_prediction"]  # <- put your "sum" columns here
    full_df["fix_percentage"] = pd.to_numeric(full_df["fix_percentage"], errors="coerce").fillna(1.0)

    full_df[summed_metrics] = full_df[summed_metrics].mul(full_df["fix_percentage"], axis=0)
    
    df_out = normalize_player_gws(full_df, GW_list, summed_metrics)
    
    risk_average = (
        full_df[full_df["GW"].isin(GW_list)]
        .groupby(["name", "GW"])["Risk_share"]
        .mean()                       # Gjennomsnitt innen hver GW
        .groupby(level="name")
        .mean()                       # Gjennomsnitt over GW-ene
    )
    risk_average_total = (
        full_df[full_df["GW"].isin(GW_list)]
        .groupby(["name", "GW"])["STD_Fantasy_points"]
        .mean()                       # Gjennomsnitt innen hver GW
        .groupby(level="name")
        .mean()                       # Gjennomsnitt over GW-ene
    )

    df_out["Risk_share"] = df_out["name"].map(risk_average)
    df_out["STD_Fantasy_points"] = df_out["name"].map(risk_average_total)
    df_out.to_csv("Model_Predictions.csv")

def Get_rows(model, metric):
    string=model+"_"+metric+".csv"
    file=pd.read_csv(string)
    return file
   

def Make_Predictions ():
    setup_dataset()
    predlength=2
    is_pred=1
    column_list = []
    column_list.append("Name")
    for k in range(predlength):
        column_list.append(f"p{k+1}")
    column_list.append("position")
    # STAT_Fantasy og STAT_Saves bidrar ikke. Simulatoren trenger fortsatt Saves_preds.
    # Stat_preds(is_pred, "Fantasy", column_list, predlength)
    # Stat_preds(is_pred, "Saves", column_list, predlength)
    for position_filter in ("GOALS", "Assist", "GC", "bps", "CBI", "cards"):
        Stat_preds(is_pred, position_filter, column_list, predlength)
    Generate_Saves_Models()
    simulation_dir = Path(__file__).resolve().parent
    # Poengberegningen leser bare lagutfall og spillersnitt. Separat kjøring gir også detaljfilene.
    run_stat_full_simulation(input_dir=simulation_dir, output_dir=simulation_dir,
                             n_sims=600, seed=20261106, write_details=False)

        #pred2=XGB(position_filter,"FWD",column_list,predlength)        
        #Generate_LSTM_preds(position_filter,column_list,predlength)
        #CLUSTER_preds(position_filter)






if __name__ == '__main__':
    Make_Predictions()
#0.0306
#0.0924
