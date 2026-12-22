Simulation rules:

Input datasets:

For Team Simulation:
"Team_prediction.csv": 
Dataset for predikert resultat XG for et lag en fix_id er prediksjonen som er interessant her.
kolonner:fixture_code,GW,team_name,team_code,XG,XGC,CS

"Defcon_preds.csv"
Dataset for predikert defcons i en match.defcon_prediction er interessant her. 
kolonner:fix_id,event,team_code,team_name,defcon_prediction,defcon_prediction_ratio

"Saves_preds.csv"
Dataset for predikert saves for et lag en fix_id.saves_prediction er interessant her.
kolonner: fix_id,event,team_code,team_name,saves_prediction,prob_saves_3_plus,prob_saves_6_plus,prob_saves_3_plus_pct,prob_saves_6_plus_pct,saves_prediction_ratio

"Team_Penalties.csv"
Dataset for predikert penalty for et lag. Penalty er interessante prediksjonern her
kolonner:date,player_team,penalty_sum,penalty_roll30_mean,Penalty,name,code
code er team code.
Sier at dersom team=code scorer mer eller lik 1 mål er det Penalty sjanse for at 1 av målene er en straffe.


For Player simulation

"Player_prediction_set.csv"
Dataset for all spillerstatistikk som brukes i simuleringen. 
Vikstigste kolonner:

fix_id: fixture id matcher med fix_id for lagprediksjoner
name: navnet til spilleren og id for spillere.
position: posisjonen til spilleren; DEF, FWD, MID eller GKP
team_code: laget til spilleren.
average_minutes: predikerte minutter for spiller.
GW. hvilken GW fix_id er i.
Goal_Weight_Share: hvor mange % av lagets mål spilleren er predikert å score
Opp_Goal_Threat_Pos: hvor mange % av målene motstanderen slipper inn fra posisjonen tilspilleren
Assist_Weight_Share: hvor mange % av lagets assists spilleren er predikert å få
Opp_Assist_Threat_Pos: hvor mange % av assistene motstanderen slipper inn fra posisjonen tilspilleren
Defcon_Weight_Share:hvor mange % av lagets defcon spilleren er predikert å få
Share_of_Defcon:hvor mange % av lagets defcon spilleren har hatt langsiktig
Share_of_Defcon_Short:hvor mange % av lagets defcon spilleren har hatt langsiktig
Rolling_adjusted_BPS_2: hvor mye ground bps spilleren i snitt har hatt langsiktig
Rolling_adjusted_BPS: hvor mye ground bps spilleren i snitt har hatt kortsiktig
Adjusted_BPS_STD: spillerens standardavvik for Adjusted_BPS over de siste 25 kampene
Pen_Number: hvor mange % av lagets straffer spilleren tar. 
Rolling_cards: hvor mange kort i snitt spilleren får hver kamp. 
Defcon_Index: Mean defcon index



Team Simulation:
For hver fix id sett sammen 1 rad til å bli Team A, Team A pred goals,Team A pred defcon,Team A pred penalty Team A pred saves Team B team B pred goals. Team B pred defcon, Team B pred penalty, team B pred saves 
kampen skal simuleres for hvert mål er possin fordelt så simuler antall mål med pred som snitt for hvert lag. 
Saves trekkes per lag og simulering: `S ~ Poisson(λ)`, der `λ = max(0, saves_prediction)`; manglende prediksjon settes til 0.
Penalty simuleres ved at hver kamp hvis lagetr er predikert til å score er det penalty sjanse for at målet er en penalty
Defcon predikeres som det er.
Output kolonner: Team A code, Team B code, per lag ha Pred Goals, Clean Sheet (0 eller 1), Pred saves, Pred defcon, Pred Penalty

Output File:
For alle simulerte rader skriv til 
"Stat_simulator_Teams2.csv"
Aggreger alle rader per kamp til gjennomsnittlig statistikker skriv til
"Stat_simulator_Teams_Avg2.csv"


Overordnet:
Input parametre: 
n_sims: antall simuleringer 
Input og output stier
Lag koden så simpel som mulig men tilstrekkelig for å dekke alle reglene.
Del opp koden så godt det lar seg gjøre i funksjoner per logisk området.
Ha en tydelig seksjon med alle formler og kalkuleringer så det er enkelt å endre på


Player simulation:

Nå skal utfallene fra "Stat_simulator_Teams2.csv" fordeles ut over spillerne.
For hver simulerte kamp:
filtrer for fix_id for spillere og team_code for hvilke av lagene de tilhærere

Fordel mål ut over spillere: 
Fordel antallmål -straffemål på følgende måte:
Bruk Calculations.goal_w trekk tilfeldig med vekt som sannynlighet for at spiller blir trukket. 
For 80% av målene skal det også fordeles 1 assist trekk tilfeldig med følgende vekter Calculations.assist_w. Assist kan ikke fordeles til spilleren som scorer 

Fordel straffemål:
Bruk pen_w til å fordele 80% av målene resten fordels som vanlig mål. 
For 80% av målene skal det også fordeles 1 assist trekk tilfeldig med følgende vekter Calculations.assist_w. Assist kan ikke fordeles til spilleren som scorer 

Fordel Clean Sheets:
Fordel Clean sheet til Alle spillere på laget som ikke har sluppet inn mål
Fordel Goals COnceeded til alle spillere lik antall målet laget slapp inn

Fordel Defcon
Fordel defcon per spiller etter: player_defcon_mean hvor team_defcon er predikert team defcon. 
For hver spiller: trekk `T ~ Student-t(df=5.44524)` og beregn `defcon = max(0, floor(player_defcon_mean - 0.02299 + 2.33875 * T + 0.5))`.

Fordel Kort
for hver spiller sannsynlighet for å få et kort =Rolling_cards*np.minimum(80, g["average_minutes"].fillna(0).to_numpy(float)) / 80

Fordel Ground BPS
For hver spiller og simulering trekkes `ground_BPS` fra en normalfordeling med gjennomsnitt `ground_bps` og standardavvik `Adjusted_BPS_STD`. Manglende standardavvik settes til 0.

Fordel Event Bonus
For hver spiller få Eventbonus i 2 deler 
basert på position:
Satser fra `GenerateConfig.py: POSITION_EVENT_BONUS`:

| Posisjon | Mål utenom straffe | Assist | Clean sheet × likelihood_of_60 |
| --- | ---: | ---: | ---: |
| GKP | 12 | 9 | 12 |
| DEF | 12 | 9 | 12 |
| MID | 18 | 9 | 0 |
| FWD | 24 | 9 | 0 |


Gjelder alle (reglene i dette dokumentet):

- Kort: `-3 * kort`.
- Straffemål: `12 * penalty_goals`. Bruk `goals - penalty_goals` for målleddet i tabellen, slik at straffemål ikke telles dobbelt.
- Redninger: `2.3 * saves`.
- Minutter: `3 * likelihood_of_60 + 3 * likelihood_of_0`.
- Innslupne mål (DEF/GKP): `-4 * goals_conceded * min(80, average_minutes) / 80`.


Fordel Bonus Poeng
For hver kamp og simulering rangeres spillere fra begge lag etter `B = int(BPS)` (desimaler kuttes; manglende BPS settes til 0). De høyeste nivåene gir `calculated_BPS = 3, 2, 1`, øvrige får 0.
Ved lik BPS følger dagens kode disse reglene:

- To deler førsteplass: begge får 3, neste BPS-nivå får 2; ingen får 1.
- Minst tre deler førsteplass: alle disse får 3, øvrige får 0.
- Delt andreplass: alle disse får 2; ingen får 1. Delt tredjeplass: alle disse får 1.


Fordel Fanatsy Poeng:
Til slutt fordeles Fanatsy poeng basert på alle foregående kalkulasjoner:
Satser fra `GenerateConfig.py: POINTS_RULES`: lik     
    "GKP": {"goal": 6, "assist": 3, "cs": 4, "start": 2},
    "DEF": {"goal": 6, "assist": 3, "cs": 4, "start": 1},
    "MID": {"goal": 5, "assist": 3, "cs": 1, "start": 2},
    "FWD": {"goal": 4, "assist": 3, "cs": 0, "start": 2},

Fantasy Poeng= (Mål+penaltymål) * POINTS_RULES[goal]+ (Assist) * POINTS_RULES[assist]+(Clean Sheet) * POINTS_RULES[cs]*likelihood_of_60+
1*likelihood_of_60+1*likelihood_of_0- Kort+(defcon>=12 if MID or FWD. defcon >=10 hvis DEF)*2 -(Innslupne mål* min(80, average_minutes) / 80`)modulo 2 (hvis def eller GKP, altså hvert 2. mål gir -1)+redninger(modulo 3 hver 3 redning git 1 poeng for GKP)+Bonus Poeng

Output File:
For alle simulerte rader skriv til (1 rad per spilller name per simulering per fix)
"Stat_simulator_Players2.csv"
Output kolonner:
name, team_code, simulering, fix_id, Fantasy_poeng, Goal_scored, Assist, Penalty Scored, Clean Sheet, Goals conceeded, Defcon, Card, Ground BPS, Event Bonus, Bonus, average_minutes, saves, save_points, defcon hit.


Aggreger alle rader per kamp til gjennomsnittlig statistikker skriv til
"Stat_simulator_Players_Avg2.csv"
Lag alle gjennomsnitt av kalkulasjoner legg til STD for Fantasy_poeng



**Legg til esktre kommentarer her**

 Kontroller duplikater, manglende lag/spillere og normaliser keeperposisjon til `GKP`.

- **Vekter og manglende verdier:** Negative/manglende vekter settes til 0 og normaliseres som `p_i = w_i / sum(w)`. Definer håndtering når summen er 0; dagens kode kan da la mål stå uten målscorer, og assist utelates når ingen har positiv assistvekt. Kontroller at fordelte spillermål summerer til lagets mål, og at andeler brukes som 0–1.


- **Keeperredninger:** Med lagets simulerte saves `S` og `f = clip(average_minutes / 90, 0, 1)` bruker dagens kode `saves = S * f` og `save_points = floor(S / 3) * f`. Andre posisjoner får 0. Dette kan gi desimaltall, og er ikke det samme som `floor(saves / 3)` etter minuttvekting.


- **Fantasy-formelen:** Bruk heltallsdivisjon, ikke modulo: `floor(goals_conceded / 2)` og `floor(S / 3)` (4 innslupne gir −2 poeng; 6 saves gir 2 før minuttvekting). '




Calculations:
        pen_w = (
            g["Pen_Number"].fillna(0).to_numpy(float)*
            np.minimum(80, g["average_minutes"].fillna(0).to_numpy(float)) / 80
        )
        
        goal_w = (
            g["Goal_Weight_Share"].fillna(0).to_numpy(float)*0.8+0.2*(g["Opp_Goal_Threat_Pos"].fillna(0).to_numpy(float)* (
            np.minimum(80, g["average_minutes"].fillna(0).to_numpy(float)) / 80
        ))
        )
        assist_w = (
            g["Assist_Weight_Share"].fillna(0).to_numpy(float)*0.8+0.2*(g["Opp_Assist_Threat_Pos"].fillna(0).to_numpy(float)* (
            np.minimum(80, g["average_minutes"].fillna(0).to_numpy(float)) / 80
        ))
        )

        # The original scorer-selection assist weights used the raw Assist_Weight_Share.
        raw_assist_w = g["Assist_Weight_Share"].fillna(0).to_numpy(float)

        defcon_share = (
            g["Defcon_Weight_Share"].fillna(0).to_numpy(float) * 0.7
            + 0.3
            * (
                g["Share_of_Defcon"].fillna(0).to_numpy(float) * 0.7
                + g["Share_of_Defcon_Short"].fillna(0).to_numpy(float) * 0.3
            )
        )

        ground_bps = (
            g["Rolling_adjusted_BPS_2"].fillna(0).to_numpy(float) * 0.7
            + g["Rolling_adjusted_BPS"].fillna(0).to_numpy(float) * 0.3
        ) * (
            np.minimum(80, g["average_minutes"].fillna(0).to_numpy(float)) / 80
        )

        player_defcon_mean = (
                    pdata["defcon_share"] * float(team_defcon)
                ) * 0.6 + 0.4 * pdata["Defcon_Index"]

        minutes = (
            pd.to_numeric(
                g["average_minutes"],
                errors="coerce",
            )
            .fillna(0)
            .to_numpy(float)
        )

        z60 = -3.045855 + 0.056203 * prediction_mins
        likelihood_of_60 = 1 / (1 + np.exp(-z60))

        z0 = -1.855427 + 0.056741 * prediction_mins
        likelihood_of_0 = 1 / (1 + np.exp(-z0))
