# SceneryX - Patch PRO_2.0.3

**Date de sortie :** 26 décembre 2026
**Canal :** `Updates/patches`

## Nouveautés de SceneryX 2.0.3

### Performance
- **Beaucoup plus léger pour votre processeur :** SceneryX occupait en permanence environ la moitié d'un cœur, même MSFS fermé, parce qu'il relisait toute votre liste d'aéroports installés toutes les 1,5 seconde. C'est corrigé : avec MSFS lancé il n'en prend plus que le quart environ (mesuré : de 57 % à 15 % d'un cœur), et presque rien sans MSFS. La 2.0.2 était aussi concernée.
- **Fenêtre et connexion plus légères :** plus de Google Fonts ni de CDN au démarrage, télémétrie GPU lue sans lancer d'outil chaque seconde, moins de vérifications système et une connexion à MSFS plus calme.

### Smart Dispatch et horloge de vol
- **Dispatch Privé / Charter :** jets d'affaires et charters privés, avec immatriculations privées générées et tirages reproductibles.
- **Une seule immatriculation pour les charters privés :** sur un avion par défaut, l'immatriculation générée par le charter est celle utilisée partout (indicatif, plan de vol SimBrief, panneau in-game, carnet de vol), au lieu d'une seconde choisie par SimBrief.
- **Votre heure de départ est respectée :** une heure personnalisée, ou celle de votre propre plan SimBrief, n'est plus remplacée par l'heure réelle. SceneryX la compare à l'horloge de MSFS, cale MSFS 30 minutes avant le départ en un clic, et EDIT TIME permet de la modifier. REAL reste le mode par défaut.
- **Horloge d'arrivée :** cliquez sur l'heure d'arrivée prévue et VALIDEZ l'heure voulue. Avant le pushback, elle décale le départ ; en vol, seule l'arrivée prévue change et le retard est recalculé. L'horloge de départ est verrouillée une fois l'étape partie.
- **Un seul bouton PAUSE :** il fige le simu et les chronos ensemble, au sol comme en vol, sans menu. Une pause compte pour zéro retard, zéro durée de vol et zéro opération de nuit, quelle que soit sa longueur. MSFS laisse tourner l'heure du monde pendant une pause : SceneryX la remet en arrière à la reprise (si MSFS refuse, le planning avance de la durée de la pause).
- **Heure de départ réelle conservée :** les heures réelles OUT et OFF et le temps de vol écoulé ne peuvent plus sauter à l'heure actuelle en plein vol.
- **Reprise d'un vol en cours** quand SceneryX redémarre (sauvegarde toutes les 10 secondes, même avion, même endroit). Un atterrissage fait pendant que SceneryX était fermé est noté « non observé » et reste hors classement.
- **Nouvel en-tête de vol** dans l'app et le panneau in-game : grille SCHED / EST / ACT avec le retard sous chaque aéroport, pastilles d'aéroport groupées (météo, jour / nuit, approche) et compte à rebours centré. Texte plus grand en VR.
- **Atterrissages plus précis :** capture haute précision du toucher, météo à 4 niveaux et analyse d'atterrissage dans le Flight Report, le rapport HTML et le panneau in-game.

### My Hangar et Pilot Hub
- Jets d'affaires et avions du Marketplace, logos des développeurs, livrées de l'iniBuilds A380 regroupées sous un seul avion, et choix « USE FOR FLIGHT / SELECTED » plus clair.
- **Sceneries par pays :** cliquez sur un pays, vos aéroports visités en haut, les autres dessous, avec le nombre de visites.
- **Classement :** seuls les pilotes qui ont volé sont listés.
- **Carnet de vol :** sauvegarde automatique quotidienne, sauvegarde avant toute réinitialisation, export CSV / JSON.
- **Rapports dans votre langue :** le Flight Report, l'analyse d'atterrissage et les rapports de performance (y compris le rapport HTML) suivent la langue choisie dans les Paramètres, français ou anglais.

### Confidentialité, sécurité et fiabilité
- Le classement et l'envoi automatique des rapports de crash sont maintenant sur demande (désactivés par défaut), avec un écran de consentement et « Delete My Leaderboard Data ». Politique de confidentialité, EULA et licences tierces mis à jour.
- Les mises à jour sont vérifiées (SHA-256) avant d'être lancées, et le serveur local ne répond que sur cet ordinateur.
- SceneryX ne supprime plus jamais une de vos sceneries lors d'un renommage ou d'une restauration : l'ancienne copie est gardée dans `SceneryX_Backups`. `Content.xml` est écrit de façon sûre et sauvegardé.
- SceneryX parle maintenant à MSFS avec son propre code SimConnect, en utilisant le SimConnect.dll déjà installé avec MSFS ou son SDK.
- Smart LOD : interrupteur à distance et listes de versions MSFS autorisées / bloquées.

## Corrections
- Le bouton PAUSE du panneau in-game était ignoré par le serveur local : corrigé.
- Le retard ne dérive plus après des pauses, et une longue pause ne se transforme plus en heures de retard ni en atterrissage de nuit.
- L'horloge ne passe plus toute seule de REAL à l'horloge de MSFS.
- Bakersfield, Baku et d'autres noms étaient pris à tort pour des packages en double. Un package sans manifeste ne fait plus planter le scan.
- Les fenêtres ouvertes depuis les Paramètres s'ouvrent maintenant devant les Paramètres.
- Le bouton SceneryX de la barre d'outils de MSFS ne disparaît plus après une désinstallation suivie d'une réinstallation de SceneryX. S'il manque, SceneryX le remet au démarrage, sauf si vous l'avez retiré vous-même dans les Paramètres.
- L'interrupteur ON / OFF de Smart LOD ne déborde plus avec les textes français.
