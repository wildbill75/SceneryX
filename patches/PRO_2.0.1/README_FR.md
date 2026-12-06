# SceneryX - Correctif PRO_2.0.1

**Date de publication :** 6 Décembre 2026
**Canal :** `Updates/patches`

## Nouveautés et Correctifs de SceneryX 2.0.1

### 1. Dispatch, Rotations & Protection Crash / Déconnexion
- **Annulation de rotation avec MSFS lancé :** Il est désormais possible d'annuler une rotation depuis le panneau Dispatch ou la mini-pilule même si Flight Simulator tourne ; l'isolation active arme automatiquement la restauration propre à la fermeture de MSFS.
- **Synchro automatique de l'heure simulateur & correction `00:XX Z` :** L'horloge Dispatch se cale automatiquement sur l'heure Zulu du simulateur avant le départ (sauf verrouillage manuel sur Real UTC) et purge les horaires résiduels de la veille.
- **Horaires prévus (`STD`/`STA`) vs horaires réels (`OUT`/`OFF`/`EST`) :** Les horaires prévus SimBrief restent affichés en permanence avec le suivi bloc-à-bloc réel en dessous.
- **Protection Crash / Déconnexion SimConnect (17B) :** Un crash ou une déconnexion en vol ne finalise plus jamais une étape à tort en `DIVERTED` et n'enregistre plus de vol sans télémétrie réelle. La rotation reste proprement reprenable via `RESUME ROTATION`, et le bouton est masqué une fois la rotation terminée.

### 2. Calibration FOQA par Avion, Télémétrie & Interface
- **Calibration Tail Strike / Wingtip par avion :** Limites géométriques FCTM par variante d'appareil (A318/A319, A320, A321, B737, gros-porteurs, régionaux, turboprops), hauteur roues calibrée, capture 20 Hz à la rotation, anti-rebond et débrief précis par phase (décollage vs atterrissage).
- **Nettoyage rétroactif automatique & Pénalité réelle :** Efface automatiquement les anciens faux positifs Tail Strike / Wingtip dans `logbook.db` au démarrage (avec sauvegarde `.bak_201_ts`), et applique `-30 pts` Airmanship + plafond `C (x0.75)` sur les vrais incidents futurs.
- **Garde-fous télémétrie & Correction Blackbox :** Sans `touchdown_fpm` réel, aucun défi d'atterrissage ne peut être validé et l'Airmanship ne vaut plus `100 %` par défaut. Correction de l'arrêt immédiat de l'enregistrement Blackbox (Desktop + panneau en jeu `sceneryx-ingame-panel` v2.0.1) et filtrage des coordonnées fantômes `KBFI`.
- **Interface française sans saut visuel & Badge version :** Suppression du tic/saut toutes les 3-5 secondes en mode français et affichage de la version complète (`PRO 2.0.1`) dans la barre supérieure.
