# SceneryX - Correctif PRO_2.0.2

**Date de publication :** 9 Décembre 2026
**Canal :** `Updates/patches`

## Nouveautés et Correctifs de SceneryX 2.0.2

### 1. Séparation MSFS 2020 / MSFS 2024 & Détection des Scènes
- **Séparation propre MSFS 2020 / MSFS 2024 :** Détection claire de la version de Flight Simulator installée avec isolation dédiée du scan, du Hangar, de l'optimiseur et de la télémétrie en cas de double installation MSFS 2020 + MSFS 2024.
- **Détection Orbx Central & dossiers liens symboliques :** Parcours sécurisé des symlinks/jonctions (Orbx Central, Addons Linker), scan complet des `.fsarchive` et normalisation renforcée des studios (`Orbx`, `Northern Sky`, `FSDG`, `Digital Design`, etc.) afin que les scènes payware ne soient plus jamais classées en Default MSFS.
- **Persistance des dossiers Settings & bouton `Browse...` GateFinder :** Sauvegarde atomique des chemins personnalisés (Community / Official / GSX) sans écrasement au rechargement, et correction du filtre de boîte de dialogue qui bloquait le bouton `Browse...` de GateFinder.

### 2. Dispatch, Pause / Reprise & Fin de Rotation
- **Correction critique `on_ground` & Pause / Reprise 1 clic en vol :** Correction du crash télémétrie en pause à partir de la Leg 2, bascule directe en 1 clic `PAUSE` / `RESUME` en vol, affichage net du badge ambre `PAUSED` sur l'onglet de la leg active et masquage du bouton `CANCEL` ambigu pendant la pause.
- **Protection de la compensation horaire (Pause & Sim Rate `x2`/`x4`) :** La resynchronisation périodique SimBrief n'écrase plus jamais les horaires compensés en vol après une pause ou une accélération temporelle ; ajout du rattrapage automatique Live Time après reprise et du rééquilibrage horaire inter-legs (plafond `x4`).
- **Retour automatique sur la carte en fin de rotation :** Dès la dernière étape terminée (`N/N COMPLETE`), la carte se déverrouille immédiatement, les tracés de route et pastilles `ALT` s'effacent, la mini-pilule disparaît et Dispatch redevient prêt pour le vol suivant.
- **Finition de la mini-pilule flottante :** Élargie pour afficher l'indicatif de vol complet sans coupure et suppression du liseré vert inférieur.

### 3. Panneau en jeu V2.0.2 & Calibration FOQA / Approches
- **Nouveau bandeau supérieur 2 colonnes dans l'In-Game Panel :** Bloc identité de vol agrandi à gauche (logo compagnie plus grand, numéro de vol, avion, immatriculation) et bloc statut/chrono à droite avec compte à rebours `24 px` très lisible (`GATE IN 31M`, distance `NM`) et bouton 1 clic `PAUSE` / `RESUME`.
- **Stabilité Glidepath calibrée & défis liés à la piste exacte :** Calibration sur le point d'aboutissement avec coupure sous `300 ft RA` et pénalité douce (`-6 pts`) pour éviter les faux positifs `UNSTABILIZED`, et attribution des challenges techniques (ex. `LFRB` `07R` vs ILS classique `25L`) strictement selon la piste SimBrief ou la piste réellement posée.
