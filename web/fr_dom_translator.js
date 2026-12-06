/* ============================================================================
 * SceneryX 2.0 — Comprehensive Lossless EN -> FR Live UI & Tooltip Translator
 * ----------------------------------------------------------------------------
 * - 100% dormant in English ('en') mode; restores exact original English text,
 *   placeholders, and tooltips from WeakMaps when switching back FR -> EN.
 * - Covers all dynamic v2.0.0 windows, popovers, badges, and tooltips when in
 *   French ('fr'): Smart Dispatch, Route Scenery Isolation, SimBrief Popover,
 *   Compact Dispatch HUD, GateFinder, Pilot Hub, FOQA Debrief, Global
 *   Leaderboard, Scenery Passport, My Hangar, Smart LOD, MSFS Graphics,
 *   My Rig & Cache, Telemetry, Pause/Cancel Rotation, Bug Report & Hardware.
 * ============================================================================ */
(function () {
    'use strict';

    // -------------------------------------------------------------------------
    // 1. EXACT PHRASE DICTIONARY (lowercase-keyed for case-tolerant lookup,
    //    matched with case-preserving output for ALL CAPS / Title / Sentence)
    // -------------------------------------------------------------------------
    const EXACT_FR = {
        // Common UI & Actions
        'cancel': 'Annuler',
        'close': 'Fermer',
        'dismiss': 'Fermer',
        'apply': 'Appliquer',
        'apply changes': 'Appliquer les modifications',
        'confirm & apply': 'Confirmer et appliquer',
        'confirm?': 'Confirmer ?',
        'save': 'Enregistrer',
        'saved ✓': 'Enregistré ✓',
        'save & quit': 'Sauvegarder & Quitter',
        'save & end duty': 'Sauvegarder & Terminer',
        'reset': 'Réinitialiser',
        'reset all': 'Tout réinitialiser',
        'restore all': 'Tout restaurer',
        'refresh': 'Actualiser',
        'rescan': 'Rescanner',
        'scanning...': 'Analyse en cours...',
        'detecting...': 'Détection...',
        'auto-detecting...': 'Auto-détection...',
        'checking': 'Vérification',
        'loading...': 'Chargement...',
        'sync': 'Synchro',
        'syncing...': 'Synchro...',
        'sync to sim': 'Synchro Sim',
        'sync to sim clock': 'Synchro heure Sim',
        'set sim clock': 'Régler heure Sim',
        'open': 'Ouvrir',
        'open folder': 'Ouvrir le dossier',
        'edit': 'Modifier',
        'generate': 'Générer',
        'gen...': 'Gén...',
        'view': 'Voir',
        'view details': 'Voir les détails',
        'view backups': 'Voir sauvegardes',
        'info': 'Infos',
        'back': 'Retour',
        '← back': '← Retour',
        '← dispatch': '← Dispatch',
        '⇄ swap': '⇄ Inverser',
        'next': 'Suivant',
        'next →': 'Suivant →',
        'got it': 'Compris',
        'understood': 'Compris',
        'unlock': 'Débloquer',
        'unlock pro': 'Débloquer Pro',
        'pro preview': 'Aperçu Pro',
        'all': 'Tous',
        'any': 'Tous',
        'none': 'Aucun',
        'unknown': 'Inconnu',
        'unknown vendor': 'Éditeur inconnu',
        'not detected': 'Non détecté',
        'unlimited': 'Illimité',
        'active': 'Actif',
        'enabled': 'Activé',
        'running': 'En cours',
        'ready': 'Prêt',
        'ready now': 'Prêt',
        'standby': 'En attente',
        'locked': 'Verrouillé',
        'parked': 'En veille',
        'cached': 'En cache',
        'completed': 'Terminé',
        '✓ done': '✓ Fait',
        'late': 'En retard',
        'on time': 'À l\'heure',
        'on-time': 'Ponctualité',
        'delayed': 'Retardé',
        'on ground': 'Au sol',
        'hidden': 'Masqués',
        'hide': 'Masquer',
        'unhide': 'Afficher',
        'favorites': 'Favoris',
        'my favorites': 'Mes favoris',
        'fav': 'Fav',
        'filters': 'Filtres',
        'or': 'ou',
        'to': 'à',
        'custom': 'Perso',
        'manual': 'Manuel',
        'native': 'Natif',
        'balanced': 'Équilibré',
        'optimal': 'Optimal',
        'optimal (on)': 'Optimal (Actif)',
        'optimum': 'Optimum',
        'calibrated': 'Calibré',
        'warning:': 'Attention :',
        'notification': 'Notification',
        'no data': 'Aucune donnée',
        'no flights': 'Aucun vol',
        'no landings': 'Aucun atterrissage',
        'unvisited': 'Non visité',
        'visited': 'Visité',
        'you': 'VOUS',
        'secret': 'Secret',
        'report': 'Rapport',
        'perf report': 'Rapport Perf',
        'retry sync': 'Réessayer synchro',
        'remember my choice': 'Mémoriser mon choix',
        'quit anyway': 'Quitter quand même',
        'minimize to tray': 'Réduire dans la barre',
        'keep scenery x open': 'Garder SceneryX ouvert',
        're-activate': 'Réactiver',
        'change': 'Changer',
        'change ×': 'Changer ×',
        '+ use': '+ Utiliser',
        '2-24 chars': '2-24 car.',
        'daylight': 'Jour',
        'golden hr': 'Heure dorée',
        'night': 'Nuit',
        'windy': 'Venteux',
        'explore': 'Explorer',
        'explorer': 'Explorateur',
        'city': 'Ville',
        'country': 'Pays',
        'city, country': 'Ville, Pays',
        'country name': 'Nom du pays',
        'airport name': 'Nom de l\'aéroport',
        'airport full name': 'Nom complet de l\'aéroport',
        'category': 'Catégorie',
        'description': 'Description',
        'state': 'État',
        'mode:': 'Mode :',
        'route': 'Route',
        'flight': 'Vol',
        'flight:': 'Vol :',
        'flights': 'Vols',
        'aircraft': 'Appareil',
        'aircraft:': 'Appareil :',
        'airlines': 'Compagnies',
        'liveries': 'Livrées',
        'livery': 'Livrée',
        'models': 'Modèles',
        'market': 'Boutique',
        'default': 'Défaut',
        'default msfs': 'MSFS par défaut',
        'official': 'Officiel',
        'with gsx': 'Avec GSX',
        'no gsx': 'Sans GSX',
        'regional': 'Régional',
        'system local': 'Heure locale',
        'auto (system local time)': 'Auto (Heure locale système)',
        'world (default)': 'Monde (Défaut)',
        'global (all)': 'Global (Tous)',
        'global (all regions)': 'Global (Toutes régions)',
        'global (clear selection)': 'Global (Effacer sélection)',
        'western europe': 'Europe de l\'Ouest',
        'eastern europe': 'Europe de l\'Est',
        'north america': 'Amérique du Nord',
        'central america': 'Amérique centrale',
        'central america & caribbean': 'Amérique centrale & Caraïbes',
        'central america & carib.': 'Amérique centrale & Car.',
        'south america': 'Amérique du Sud',
        'asia': 'Asie',
        'middle east': 'Moyen-Orient',
        'north africa': 'Afrique du Nord',
        'sub-saharan africa': 'Afrique subsaharienne',
        'oceania': 'Océanie',
        'pacific ocean': 'Océan Pacifique',

        // Smart Dispatch & All Popovers
        'smart dispatch': 'Smart Dispatch',
        'airline preference': 'Compagnie préférée',
        'airline & flight': 'Compagnie & Vol',
        'airline & aircraft': 'Compagnie & Appareil',
        'aircraft filter': 'Filtre appareil',
        'registration': 'Immatriculation',
        'registrations': 'Immatriculations',
        'duration': 'Durée',
        'duration (per leg)': 'Durée (par étape)',
        'leg duration': 'Durée d\'étape',
        'any time': 'Toute durée',
        'any duration': 'Toute durée',
        'any time (0h - 18h+)': 'Toute durée (0h - 18h+)',
        'leg < 1h': 'Étape < 1h',
        'leg 1-2h': 'Étape 1-2h',
        'leg 2-4h': 'Étape 2-4h',
        'leg 4h+': 'Étape 4h+',
        'all airlines': 'Toutes compagnies',
        'my hangar': 'Mon Hangar',
        'my hangar (all)': 'Mon Hangar (Tous)',
        'keep': 'Garder',
        'select departure': 'Choisir le départ',
        'select destination': 'Choisir la destination',
        'select or type route': 'Choisir ou saisir une route',
        'click airport on map or type icao': 'Cliquez sur un aéroport sur la carte ou tapez un OACI',
        'click second airport on map or type icao': 'Cliquez sur un 2e aéroport sur la carte ou tapez un OACI',
        'type icao or click map': 'Tapez OACI ou cliquez sur la carte',
        'generate random rotation': 'Générer une rotation aléatoire',
        'random rotation': 'Rotation aléatoire',
        '1 leg': '1 étape',
        '2 legs': '2 étapes',
        '3 legs': '3 étapes',
        '4 legs': '4 étapes',
        '+ next leg': '+ Étape suiv.',
        '+ add return': '+ Vol retour',
        'reroll': 'Relancer',
        'rolling...': 'Tirage...',
        'pause rotation': 'Mettre en pause',
        'resume rotation': 'Reprendre rotation',
        'cancel rotation': 'Annuler la rotation',
        'keep rotation': 'Garder la rotation',
        'discard saved rotation': 'Supprimer rotation sauvée',
        'discard rotation & quit': 'Abandonner & Quitter',
        'resume saved rotation': 'Reprendre rotation sauvée',
        'back to active leg': 'Retour étape active',
        'real utc': 'UTC réel',
        'sim zulu': 'Zulu simu',
        'live on time': 'En direct · À l\'heure',
        'msfs running:': 'MSFS en cours :',
        'this rotation will be cancelled now. active scenery isolation stays safe while msfs runs and will automatically restore as soon as msfs closes.': 'Cette rotation sera annulée immédiatement. L\'isolation de scènes reste protégée tant que MSFS tourne et sera restaurée automatiquement dès la fermeture de MSFS.',
        'cancel current rotation (isolated sceneries will auto-restore when msfs closes)': 'Annuler la rotation actuelle (les scènes isolées seront restaurées à la fermeture de MSFS)',
        'rotation cancelled | isolated sceneries will auto-restore when msfs closes.': 'Rotation annulée | les scènes isolées seront restaurées à la fermeture de MSFS.',
        'real': 'Réel',
        'sim': 'Sim',
        'sim +30m': 'Sim +30m',
        'now + 30 min': 'Maintenant + 30 min',
        'departure clock': 'Horloge de départ',
        'leg 1 std (utc)': 'STD Étape 1 (UTC)',
        'std utc': 'STD UTC',
        'optimize': 'Optimiser',
        'optimize & apply': 'Optimiser & Appliquer',
        'optimize all': 'Tout optimiser',
        'optimizing...': 'Optimisation...',
        'optimized ✓': 'Optimisé ✓',
        'restoring...': 'Restauration...',
        'restoring full scenery library...': 'Restauration complète de la bibliothèque...',
        'full library active | ready for route isolation': 'Bibliothèque complète active | Prêt pour l\'isolation de route',
        'select a departure and destination on the map, type icaos above, or generate a random rotation': 'Sélectionnez un départ et une destination sur la carte, tapez les OACI ou générez une rotation aléatoire',
        'dispatch leg to simbrief': 'Envoyer l\'étape vers SimBrief',
        'open simbrief': 'Ouvrir SimBrief',
        'load / refresh ofp': 'Charger / Actualiser OFP',
        'save & fetch ofp': 'Enregistrer & Charger OFP',
        'import ofp into scenery x': 'Importer l\'OFP dans SceneryX',
        'active in simbrief': 'Actif dans SimBrief',
        'in flight - ofp locked': 'En vol - OFP verrouillé',
        'route scenery isolation': 'Isolation des scènes de route',
        'isolation scope': 'Portée d\'isolation',
        'scenery isolation mode': 'Mode d\'isolation des scènes',
        'scenery isolation:': 'Isolation des scènes :',
        'isolation explanation': 'Explication de l\'isolation',
        'simbrief alternates': 'Dégagements SimBrief',
        'simbrief route': 'Route SimBrief',
        'est. savings': 'Économies est.',
        'apply isolation': 'Appliquer l\'isolation',
        'update isolation': 'Mettre à jour l\'isolation',
        'update optimize': 'Mettre à jour',
        'direct a to b': 'Direct A vers B',
        'en-route corridor': 'Couloir en route',
        'no route overlay': 'Sans superposition de route',
        'no scenery optimization': 'Sans optimisation de scènes',
        'none (strict route isolation only)': 'Aucun (Isolation de route stricte)',
        'multi-leg rotation union active': 'Union multi-étapes active',
        'detach dispatch ×': 'Détacher Dispatch ×',
        'clear route': 'Effacer route',
        'dispatch flight from here': 'Lancer un vol depuis ici',
        'dispatch flight criteria': 'Critères de vol Dispatch',
        'map display filters': 'Filtres d\'affichage carte',
        'discovery & wx': 'Découverte & Météo',
        'solar lighting': 'Éclairage solaire',
        'owned dest only': 'Dest. possédées uniq.',
        'livery owned': 'Livrée possédée',
        'boost new': 'Priorité nouveautés',
        'new only': 'Nouveautés uniq.',
        'challenging approaches (cat b/c)': 'Approches techniques (Cat B/C)',
        'hide non-eligible (dimmed) airports': 'Masquer les aéroports non éligibles',
        'click: solo / shift: multi': 'Clic : Solo / Maj : Multi',
        'origin airport locked': 'Aéroport de départ verrouillé',
        'fly from': 'Partir de',
        'fly to': 'Voler vers',
        'round trip': 'Aller-retour',
        'manual flight': 'Vol manuel',
        'free flight': 'Vol libre',
        'free choice': 'Libre choix',
        'real-world schedule': 'Horaire réel',
        'scheduled': 'Programmé',
        'direct / custom route': 'Route directe / personnalisée',
        'other viable hangar aircraft': 'Autres appareils compatibles du Hangar',
        'generic / no specific livery': 'Générique / Sans livrée spécifique',
        'no routes match current filters': 'Aucune route ne correspond aux filtres',
        'no enabled hangar aircraft has viable routes for the current selection.': 'Aucun appareil actif du Hangar n\'a de route compatible pour cette sélection.',
        'dispatch backend initializing...': 'Initialisation du moteur Dispatch...',
        'failed to query dispatch engine.': 'Échec de requête vers le moteur Dispatch.',
        'rotation changed | click update optimize to sync scenery isolation': 'Rotation modifiée | Cliquez sur Mettre à jour pour synchroniser l\'isolation',
        'rotation updated for simbrief/dispatch | scenery isolation on disk is locked while msfs is running': 'Rotation mise à jour pour SimBrief/Dispatch | Isolation disque verrouillée tant que MSFS tourne',
        'gsx deboarding in progress - wait before next ofp': 'Débarquement GSX en cours - patientez avant le prochain OFP',
        'active rotation in progress': 'Rotation active en cours',
        'cancel this rotation and return to dispatch?': 'Annuler cette rotation et revenir au Dispatch ?',
        'no legs have been flown yet. cancel this rotation and return to dispatch?': 'Aucune étape n\'a encore été volée. Annuler cette rotation et revenir au Dispatch ?',
        'already-flown legs, foqa scores, and earned career points remain safely preserved in pilot hub.': 'Les étapes déjà volées, scores FOQA et points de carrière restent sauvegardés dans le Pilot Hub.',
        'active route scenery isolation will also be restored to your full library.': 'L\'isolation des scènes de route sera également restaurée sur toute votre bibliothèque.',
        'freeze sim & timer': 'Figer Sim & Chrono',
        'trigger full msfs simulation pause and freeze rotation timers.': 'Met MSFS en pause complète et fige le chronomètre de rotation.',
        'hold timer only': 'Figer chrono seul',
        'keep msfs & gsx running; freeze rotation countdown until you resume.': 'Laisse MSFS et GSX actifs ; fige le décompte jusqu\'à votre reprise.',
        'snapshot aircraft, stand & rotation to finish in a future session.': 'Sauvegarde avion, porte et rotation pour reprendre dans une future session.',
        'hold timer only and save & end duty are available on the ground between legs.': 'Figer chrono seul et Sauvegarder & Terminer sont disponibles au sol entre deux étapes.',
        'you have an uncompleted multi-leg rotation in progress. save a full rotation and aircraft snapshot to resume later, or discard it before quitting.': 'Vous avez une rotation multi-étapes en cours. Sauvegardez un instantané complet pour reprendre plus tard, ou abandonnez-la avant de quitter.',
        'saved hold': 'Sauvegarde en attente',
        'snapshot': 'Instantané',
        'sim pause': 'Pause Sim',
        'no active flight': 'Aucun vol actif',
        'active flight': 'Vol actif',
        'waiting for flight': 'En attente de vol',
        'launch gatefinder': 'Lancer GateFinder',

        // Pilot Hub, FOQA, Passport & Global Leaderboard
        'pilot hub': 'Pilot Hub',
        'inspect map': 'Voir sur la carte',
        'inspect full-screen map': 'Carte plein écran',
        'back to pilot hub': 'Retour au Pilot Hub',
        'exit to library ×': 'Retour bibliothèque ×',
        'overall grade': 'Note globale',
        'cabin smoothness -': 'Douceur cabine -',
        'cabin smoothness --': 'Douceur cabine --',
        'career points': 'Points carrière',
        'block hours': 'Heures bloc',
        'avg -- per leg': 'Moy. -- / étape',
        'within 15m of sta': 'À ±15 min du STA',
        'scenery': 'Scènes',
        'leaderboard': 'Classement',
        'stats': 'Stats',
        'completed flights are logged automatically upon gate arrival.': 'Les vols terminés sont enregistrés automatiquement à l\'arrivée en porte.',
        'complete a dispatched flight to populate your approach quality, personal records, airlines, and aircraft stats.': 'Terminez un vol depuis Dispatch pour alimenter votre qualité d\'approche, records personnels, compagnies et flotte.',
        'complete flights to build your visited airports list.': 'Terminez des vols pour alimenter votre liste d\'aéroports visités.',
        'complete flights to visualize your flown network on the map': 'Terminez des vols pour visualiser votre réseau sur la carte',
        'no flights logged in this period': 'Aucun vol enregistré sur cette période',
        'no airlines logged in this period.': 'Aucune compagnie enregistrée sur cette période.',
        'no approach tracking yet': 'Aucun suivi d\'approche pour l\'instant',
        'no punctuality data yet': 'Aucune donnée de ponctualité pour l\'instant',
        'no scored landings yet': 'Aucun atterrissage noté pour l\'instant',
        'all time': 'Tout',
        'last 30d': '30 jours',
        'last 90d': '90 jours',
        'approach & flight quality': 'Qualité d\'approche & vol',
        'personal records': 'Records personnels',
        'airlines flown': 'Compagnies volées',
        'aircraft flown': 'Appareils volés',
        'pilot achievements': 'Succès pilote',
        'loading 24 pilot achievement badges...': 'Chargement des 24 badges pilote...',
        'click badge to replay unlock animation': 'Cliquer sur un badge pour revoir l\'animation',
        'new badge unlocked': 'Nouveau badge débloqué',
        'hidden achievement': 'Succès secret',
        'payware explored': 'Payware explorés',
        'freeware explored': 'Freeware explorés',
        'flown network': 'Réseau volé',
        'flight network map': 'Carte du réseau de vols',
        'all countries': 'Tous les pays',
        'pilot': 'Pilote',
        'rotations': 'Rotations',
        'best landing': 'Meilleur atterrissage',
        'best touchdown': 'Meilleur toucher',
        'best rotation': 'Meilleure rotation',
        'best rotations': 'Meilleures rotations',
        'smoothest landings': 'Atterrissages les plus doux',
        'softest landing': 'Toucher le plus doux',
        'strongest crosswinds': 'Vents traversiers max',
        'max crosswind': 'Vent traversier max',
        'best centerline': 'Meilleur axe piste',
        'longest leg': 'Plus longue étape',
        'touchdown': 'Toucher',
        'crosswind': 'Vent traversier',
        'centerline': 'Axe de piste',
        'centerline & stability': 'Axe & Stabilité',
        'landing smoothness': 'Douceur d\'atterrissage',
        'cabin': 'Cabine',
        'cabin & punctuality': 'Cabine & Ponctualité',
        'punctuality': 'Ponctualité',
        'airmanship': 'Pilotage',
        'mechanical stress': 'Contrainte mécanique',
        'operational challenges & conditions': 'Défis opérationnels & Conditions',
        'grade & points': 'Note & Points',
        'grade': 'Note',
        'points': 'Points',
        'rotation bonus': 'Bonus rotation',
        'foqa flight debrief': 'Débriefing de vol FOQA',
        'flight report': 'Rapport de vol',
        'balked landing / touch & go': 'Atterrissage interrompu / Touch & Go',
        'balked landing (attempt #1):': 'Atterrissage interrompu (Essai #1) :',
        'telemetry benchmark recorded': 'Benchmark télémétrie enregistré',
        'offline | showing cached standings': 'Hors ligne | Classement en cache affiché',
        'no pilots ranked in this category yet. click sync after completing a flight to appear on the global board.': 'Aucun pilote classé dans cette catégorie. Cliquez sur SYNCHRO après un vol pour apparaître au classement.',
        'no pilots ranked yet. complete a flight in dispatch and click sync to join the global standings.': 'Aucun pilote classé. Terminez un vol dans Dispatch puis cliquez sur SYNCHRO pour rejoindre le classement.',
        'no touchdown records synced yet. complete a flight and click sync to rank on the global board.': 'Aucun record de toucher synchronisé. Terminez un vol et cliquez sur SYNCHRO.',
        'no multi-leg rotation scores synced yet. complete a rotation in dispatch and click sync to rank here.': 'Aucun score de rotation synchronisé. Terminez une rotation et cliquez sur SYNCHRO.',
        'no crosswind landing records synced yet. land in crosswind conditions and click sync to appear here.': 'Aucun record de vent traversier synchronisé. Atterrissez par vent de travers et cliquez sur SYNCHRO.',
        'reset pilot logbook': 'Réinitialiser le carnet de vol',
        'confirm logbook reset': 'Confirmer la réinitialisation',
        'career wipe': 'Effacement carrière',
        'type reset to confirm': 'Tapez RESET pour confirmer',
        'this will permanently delete all logged flights, rotations, career points, unlocked badges, and reset your community leaderboard score to 0. your scenery database, hangar, and app settings will not be affected.': 'Ceci supprimera définitivement tous vos vols enregistrés, rotations, points carrière, badges débloqués et remettra votre score classement à 0. Vos scènes, votre hangar et vos réglages ne seront PAS affectés.',
        'preserved intact:': 'Conservés intacts :',
        'preserved:': 'Conservé :',
        'scenery database, hangar configuration, simbrief & gsx paths, app settings, and your pilot callsign.': 'Base de scènes, configuration du Hangar, chemins SimBrief & GSX, réglages et votre indicatif pilote.',

        // My Hangar
        'active hangar fleet': 'Flotte active du Hangar',
        '+ add aircraft from msfs library': '+ Ajouter un avion de la bibliothèque MSFS',
        'installed airline liveries': 'Livrées compagnies installées',
        'simbrief airframes': 'Cellules SimBrief',
        'favorite or hide': 'Favori ou masquer',
        'msfs lib': 'Biblio MSFS',
        'logbook': 'Carnet de vol',

        // Performance Suite, Smart LOD, Graphics, My Rig, Telemetry
        'smart dynamic terrain lod engine': 'Moteur Smart LOD dynamique',
        'dynamic lod thresholds & targets': 'Seuils & cibles LOD dynamiques',
        '2d display': 'Écran 2D',
        '2d monitor': 'Moniteur 2D',
        'vr headset': 'Casque VR',
        'desktop display': 'Écran bureau',
        'terrain lod (tlod)': 'Terrain LOD (TLOD)',
        'objects lod (olod)': 'Objets LOD (OLOD)',
        'floor:': 'Sol :',
        'cruise:': 'Croisière :',
        'alt:': 'Alt. :',
        'dynamic range (floor to cruise)': 'Plage dynamique (Sol vers Croisière)',
        'profiles management': 'Gestion des profils',
        'save profile': 'Enregistrer profil',
        'apply profile': 'Appliquer profil',
        'no saved profiles yet': 'Aucun profil enregistré',
        'estimated cpu pressure': 'Pression CPU estimée',
        'estimated hardware pressure': 'Pression matérielle estimée',
        'cpu pressure': 'Pression CPU',
        'cpu / mainthread impact': 'Impact CPU / MainThread',
        'gpu / vram impact': 'Impact GPU / VRAM',
        'system impact': 'Impact système',
        'confirm graphics changes // usercfg.opt': 'Confirmer modifications graphiques // UserCfg.opt',
        'current (usercfg.opt)': 'Actuel (UserCfg.opt)',
        'proposed value': 'Valeur proposée',
        'setting name': 'Nom du réglage',
        'setting': 'Réglage',
        'sandbox preview': 'Aperçu brouillon',
        'graphics profile optimized': 'Profil graphique optimisé',
        'restore original cfg': 'Restaurer CFG original',
        'restore saved configuration': 'Restaurer configuration sauvée',
        'revert your msfs graphics configuration safely': 'Revenez en sécurité sur votre configuration graphique MSFS',
        '↻ reload usercfg.opt': '↻ Recharger UserCfg.opt',
        'performance monitoring': 'Suivi des performances',
        'start monitoring': 'Démarrer le suivi',
        'stop monitoring': 'Arrêter le suivi',
        'recorded flight reports': 'Rapports de vol enregistrés',
        'select a recorded report...': 'Sélectionner un rapport...',
        'select a report to view details...': 'Sélectionner un rapport pour voir les détails...',
        'open reports folder': 'Ouvrir dossier des rapports',
        'refresh past reports': 'Actualiser anciens rapports',
        'loading recorded flight benchmarks...': 'Chargement des benchmarks de vol...',
        '30s trend': 'Tendance 30s',
        'rig architecture': 'Architecture PC',
        'windows diagnosis': 'Diagnostic Windows',
        'windows display subsystem': 'Sous-système d\'affichage Windows',
        'display refresh cadence': 'Fréquence de rafraîchissement écran',
        'select msfs active display:': 'Sélectionner l\'écran actif MSFS :',
        'target 1/2 sync:': 'Cible 1/2 Sync :',
        'hardware baseline automatically detected: cpu, gpu, ram, nvme & display.': 'Base matérielle détectée automatiquement : CPU, GPU, RAM, NVMe et écran.',
        'scanning system and hardware...': 'Analyse du système et du matériel...',
        'detecting windows os and gpu settings for optimal msfs performance.': 'Détection des réglages Windows et GPU pour des performances MSFS optimales.',
        'safe update mode (community quarantine)': 'Mode Mise à jour sécurisée (Quarantaine Community)',
        'prepare for update': 'Préparer la mise à jour',
        'park your community folders before updating msfs, then restore them in one click.': 'Mettez vos dossiers Community à l\'abri avant une mise à jour MSFS, puis restaurez-les en un clic.',
        'msfs & shader cache cleaner': 'Nettoyeur de caches MSFS & Shaders',
        'purge all caches': 'Purger tous les caches',
        'purge directx & nvidia shader caches': 'Purger caches Shaders DirectX & NVIDIA',
        'directx shader cache': 'Cache Shaders DirectX',
        'current disk occupancy': 'Espace disque occupé',
        'recommended: 10 gb': 'Recommandé : 10 Go',
        'scanning msfs caches...': 'Analyse des caches MSFS...',
        'scanning simulator and gpu caches...': 'Analyse des caches simulateur et GPU...',
        'scanning active community ramp & traffic add-ons...': 'Analyse des addons sol et trafic Community...',
        'community add-on a/b test radar': 'Radar test A/B addons Community',
        'msfs closed - ready': 'MSFS fermé - Prêt',
        'msfs running': 'MSFS en cours',
        'msfs is currently running': 'MSFS est actuellement en cours d\'exécution',
        'sim running - locked': 'Sim actif - Verrouillé',
        'simconnect live': 'SimConnect actif',
        'closing sceneryx stops the vr in-game panel and smart lod server while msfs is running.': 'Fermer SceneryX arrête le panneau VR en jeu et le serveur Smart LOD tant que MSFS tourne.',
        'external tools detected': 'Outils externes détectés',
        'msfs autofps active': 'MSFS AutoFPS actif',
        'external autofps detected in background.': 'AutoFPS externe détecté en arrière-plan.',
        'close auto fps': 'Fermer AutoFPS',
        'keep auto fps': 'Conserver AutoFPS',
        'close autofps and activate smart lod': 'Fermer AutoFPS et activer Smart LOD',
        'autofps directly conflicts with sceneryx smart lod memory offsets. running both concurrently causes write collisions and stutter.': 'AutoFPS entre en conflit direct avec les adresses mémoire de Smart LOD. Lancer les deux en même temps provoque des collisions et des saccades.',
        'smart lod locked: msfs autofps is active in background. disable or close autofps to re-enable smart lod.': 'Smart LOD verrouillé : MSFS AutoFPS tourne en arrière-plan. Fermez AutoFPS pour réactiver Smart LOD.',
        'frame limiter conflict': 'Conflit de limiteur d\'images',
        'enforce 2d target': 'Appliquer cible 2D',
        'enforce vr target': 'Appliquer cible VR',
        'run uncapped (off)': 'Sans limite (OFF)',
        'gpu driver & control panel': 'Pilote GPU & Panneau de contrôle',
        'detected graphics card': 'Carte graphique détectée',
        'current driver:': 'Pilote actuel :',
        'latest available:': 'Dernier disponible :',
        'open nvidia app': 'Ouvrir NVIDIA App',
        'open windows graphics settings': 'Ouvrir paramètres graphiques Windows',
        'gpu scheduling (hags)': 'Planification GPU (HAGS)',
        'toggle hags via registry (uac elevation)': 'Basculer HAGS via registre (UAC)',
        'resizable bar bios activation guide': 'Guide d\'activation Resizable BAR (BIOS)',
        'step 1: enter uefi bios': 'Étape 1 : Entrer dans le BIOS UEFI',
        'step 2: enable above 4g decoding': 'Étape 2 : Activer Above 4G Decoding',
        'step 3: enable re-size bar support': 'Étape 3 : Activer Re-Size BAR Support',
        'step 4: save & restart': 'Étape 4 : Enregistrer et redémarrer',

        // Library, Scenery Audit, Airport Inspector, Loadout, Bug Report & Settings
        'audit addons': 'Audit Scènes',
        'scenery audit // addon classification & pricing': 'Audit des scènes // Classification & Prix',
        'export sceneries': 'Exporter les scènes',
        'price paid / est.': 'Prix payé / Est.',
        'classification': 'Classification',
        'package / icao': 'Paquet / OACI',
        'package audit': 'Audit des paquets',
        'preview audit': 'Aperçu de l\'audit',
        'loading package isolation audit...': 'Chargement de l\'audit d\'isolation...',
        'flight log & live weather': 'Carnet de vol & Météo en direct',
        'click to fetch live noaa metar': 'Cliquer pour charger le METAR NOAA',
        'back to airport': 'Retour à l\'aéroport',
        'select an airport': 'Sélectionner un aéroport',
        'select an airport to inspect': 'Sélectionner un aéroport à inspecter',
        'no airport': 'Aucun aéroport',
        'custom addon active': 'Scène personnalisée active',
        '⇄ switch to freeware': '⇄ Passer en Freeware',
        '⇄ switch to payware': '⇄ Passer en Payware',
        'available addons': 'Scènes disponibles',
        'active sceneries': 'Scènes actives',
        'all active': 'Toutes actives',
        'all active (default library)': 'Toutes actives (Bibliothèque par défaut)',
        'all addons': 'Tous les addons',
        'all categories / all regions': 'Toutes catégories / Toutes régions',
        'all clear: route sceneries & gsx ready': 'Tout est prêt : scènes de route & GSX OK',
        'all profiles': 'Tous les profils',
        'all ratings (0★)': 'Toutes notes (0★)',
        'pricing model': 'Modèle tarifaire',
        'scenery source': 'Source de scène',
        'airport type': 'Type d\'aéroport',
        'gsx profile': 'Profil GSX',
        'min rating': 'Note min.',
        'region': 'Région',
        'regions & countries': 'Régions & Pays',
        'saved loadout profiles': 'Profils Loadout enregistrés',
        'new loadout profile': 'Nouveau profil Loadout',
        'edit loadout rules': 'Modifier règles Loadout',
        'pin airports on map': 'Épingler des aéroports sur la carte',
        'pinned airports (always keep active)': 'Aéroports épinglés (toujours actifs)',
        'save pins': 'Enregistrer les épingles',
        'include scenery categories': 'Inclure les catégories de scènes',
        'base environment:': 'Environnement de base :',
        'base active:': 'Base active :',
        'base parked:': 'Base en veille :',
        'route overlay:': 'Superposition de route :',
        'target scope:': 'Portée cible :',
        'data maintenance & reset': 'Maintenance & Réinitialisation',
        'reset local scenery index or erase pilot hub flight history': 'Réinitialiser l\'index local ou effacer l\'historique de vols du Pilot Hub',
        'simbrief pilot id or username:': 'ID Pilote ou pseudo SimBrief :',
        'bug report & diagnostic assistant': 'Rapport de bug & Assistant diagnostic',
        'submit diagnostic report': 'Envoyer le rapport diagnostic',
        'copy incident id': 'Copier l\'ID incident',
        'copy markdown report': 'Copier rapport Markdown',
        'history folder': 'Dossier historique',
        'self-test error': 'Test d\'erreur',
        'incident report generated & saved': 'Rapport d\'incident généré et sauvegardé',
        'diagnostic data transparency preview': 'Aperçu de transparence des données',
        'loading diagnostic preview...': 'Chargement de l\'aperçu diagnostic...',
        'include application window screenshot (anonymized)': 'Inclure une capture anonymisée de la fenêtre',
        'include runtime logs & user action breadcrumbs (scrubbed of personal paths)': 'Inclure les journaux et actions récentes (sans chemins personnels)',
        'legal & compliance': 'Mentions légales & Conformité',
        'privacy policy': 'Politique de confidentialité',
        'third-party licenses': 'Licences tierces',
        'read full eula & privacy policy': 'Lire le CLUF et la Politique de confidentialité',
        'tile windows': 'Organiser les fenêtres',
        'satellite': 'Satellite',
        'street map': 'Plan',
        'vfr chart': 'Carte VFR',
        'ifr enroute': 'Carte IFR',
        'sort: icao (a–z)': 'Tri : OACI (A–Z)',
        'sort: creator / folder (a–z)': 'Tri : Créateur / Dossier (A–Z)',
        'sort: price (high ➔ low)': 'Tri : Prix (Décroissant)',
        'system nominal': 'Système nominal',
        'scan complete': 'Analyse terminée',
        'scanning packages...': 'Analyse des paquets...',
        'scanning gsx profiles': 'Analyse des profils GSX',
        '• 1-click freeware / payware switch & creator inspection': '• Bascule Freeware / Payware en 1 clic & inspection créateur',
        '• blackbox & engine active': '• Boîte noire & moteur actifs',
        'flight mission:': 'Mission de vol :',
        'ifr airliner': 'Avion de ligne IFR',
        'vfr ga:': 'Aviation Générale VFR :',
        'ifr liners:': 'Liners IFR :',
        'step 1': 'Étape 1',
        'step 2': 'Étape 2',
        'step 3': 'Étape 3',

        // Common Tooltips
        'cancel current rotation': 'Annuler la rotation en cours',
        'resize horizontally or vertically': 'Redimensionner horizontalement ou verticalement',
        'click to toggle visited / unvisited status': 'Cliquer pour basculer Visité / Non visité',
        'cruise lod setting above transition altitude': 'Valeur LOD croisière au-dessus de l\'altitude de transition',
        'floor lod below transition altitude': 'Valeur LOD sol sous l\'altitude de transition',
        'transition altitude in feet agl': 'Altitude de transition en pieds AGL',
        'view existing profiles': 'Voir les profils existants',
        'save current settings as profile': 'Enregistrer les réglages actuels comme profil',
        'reset to estimated catalog price': 'Réinitialiser au prix catalogue estimé',
        'save price': 'Enregistrer le prix',
        'save price (price > 0 automatically sets category to payware)': 'Enregistrer le prix (Prix > 0 passe automatiquement en Payware)',
        'save price (price > 0 auto-switches to payware)': 'Enregistrer le prix (Prix > 0 passe automatiquement en Payware)',
        '1-click append return flight with matching airline & turnaround': 'Ajouter le vol retour en 1 clic avec même compagnie et temps d\'escale',
        'promote current arrival airport as next hub to add another leg (up to 4 legs)': 'Utiliser l\'arrivée actuelle comme nouveau départ pour ajouter une étape (max 4)',
        'generate a 1-leg random flight': 'Générer un vol aléatoire d\'1 étape',
        'generate a 2-leg random rotation': 'Générer une rotation aléatoire de 2 étapes',
        'generate a 3-leg random rotation': 'Générer une rotation aléatoire de 3 étapes',
        'generate a 4-leg random rotation': 'Générer une rotation aléatoire de 4 étapes',
        'generate a 1-leg real single-airline flight': 'Générer un vol réel d\'1 étape sur une compagnie',
        'generate a complete 2-leg real single-airline rotation (pro)': 'Générer une rotation réelle complète de 2 étapes (Pro)',
        'generate a complete 3-leg real single-airline rotation (pro)': 'Générer une rotation réelle complète de 3 étapes (Pro)',
        'generate a complete 4-leg real single-airline crew rotation (pro)': 'Générer une rotation équipage réelle complète de 4 étapes (Pro)',
        'generates a realistic 1 to 4-leg rotation across your active scenery library (payware, freeware & asobo filters) using only enabled aircraft from my hangar and any airline, aircraft, or duration locked above.': 'Génère une rotation réaliste de 1 à 4 étapes sur vos scènes actives avec vos avions activés du Hangar et les filtres verrouillés ci-dessus.',
        'filter by operating airline (cross-linked with your hangar liveries & fleet)': 'Filtrer par compagnie aérienne (croisé avec vos livrées & votre flotte du Hangar)',
        'filter compatible aircraft from my hangar': 'Filtrer les appareils compatibles depuis Mon Hangar',
        'adjust minimum & maximum flight duration per leg': 'Ajuster la durée minimale et maximale par étape',
        'any flight duration per leg': 'Toute durée de vol par étape',
        'any flight duration per leg (0h to 18h+)': 'Toute durée de vol par étape (0h à 18h+)',
        'short hops under 1 hour per leg (<= 65 min)': 'Sauts courts de moins d\'1 heure par étape (<= 65 min)',
        'short-to-medium legs between 1h and 2h (60-125 min)': 'Étapes courtes à moyennes entre 1h et 2h (60-125 min)',
        'medium-haul legs between 2h and 4h (120-245 min)': 'Étapes moyen-courrier entre 2h et 4h (120-245 min)',
        'longer legs of 4 hours or more (>= 240 min)': 'Étapes longues de 4 heures ou plus (>= 240 min)',
        'change departure airport (or cancel adding next leg)': 'Changer l\'aéroport de départ (ou annuler l\'ajout d\'étape)',
        'enter 4-letter origin icao or click an airport on the map': 'Tapez un code OACI de départ à 4 lettres ou cliquez sur la carte',
        'enter 4-letter destination icao directly (or pick from dropdown / map)': 'Tapez un code OACI de destination à 4 lettres (ou cliquez sur la liste / carte)',
        'open my hangar to configure enabled aircraft, favorites, simbrief airframes & liveries': 'Ouvrir Mon Hangar pour gérer vos avions actifs, favoris, cellules SimBrief et livrées',
        'map display filters (pricing, source, airport type, region, gsx, rating) & dispatch flight criteria': 'Filtres d\'affichage carte (tarif, source, type, région, GSX, note) & critères Dispatch',
        'launch gatefinder alongside msfs / simbrief': 'Lancer GateFinder avec MSFS / SimBrief',
        'reopen smart dispatch panel': 'Rouvrir le panneau Smart Dispatch',
        'exit dispatch mode': 'Quitter le mode Dispatch',
        'clear active flight route': 'Effacer la route de vol active',
        'clear origin': 'Effacer le départ',
        'clear destination': 'Effacer la destination',
        'clear airline search': 'Effacer la recherche compagnie',
        'clear aircraft search': 'Effacer la recherche avion',
        'clear airport search': 'Effacer la recherche aéroport',
        'clear livery filter': 'Effacer le filtre livrée',
        'unlock & reset to all airlines': 'Déverrouiller et réinitialiser sur Toutes compagnies',
        'unlock & reset to my hangar (all)': 'Déverrouiller et réinitialiser sur Mon Hangar (Tous)',
        'unlock & reset to any time': 'Déverrouiller et réinitialiser sur Toute durée',
        'open centered simbrief dispatch popup pre-filled with departure, arrival, airline, flight number, selected aircraft, registration & matched airframe': 'Ouvrir le popup SimBrief pré-rempli (Départ, Arrivée, Compagnie, N° vol, Appareil, Immatriculation & Cellule)',
        'select installed livery / registration or simbrief saved airframe': 'Choisir une livrée / immatriculation installée ou une cellule SimBrief',
        'currently active simbrief ofp imported by fenix, pmdg & gsx': 'OFP SimBrief actuellement actif (importé par Fenix, PMDG & GSX)',
        'dispatched to simbrief': 'Envoyé vers SimBrief',
        'saved locally | click re-activate to push this leg back as your active simbrief ofp': 'Sauvegardé localement | Cliquez sur Réactiver pour repousser cette étape comme OFP SimBrief actif',
        'minimize pilot hub and inspect your full-screen flight network map': 'Réduire le Pilot Hub pour explorer la carte réseau plein écran',
        'minimize pilot hub to inspect your full-screen flown routes and visited airport badges': 'Réduire le Pilot Hub pour inspecter vos routes volées et aéroports visités',
        'return to pilot hub panel': 'Retourner au panneau Pilot Hub',
        'exit pilot hub map mode and restore scenery library map': 'Quitter le mode carte Pilot Hub et restaurer la carte des scènes',
        'close pilot hub': 'Fermer le Pilot Hub',
        'close my hangar': 'Fermer Mon Hangar',
        'close flight report': 'Fermer le rapport de vol',
        'drag to move pilot hub window': 'Glisser pour déplacer le Pilot Hub',
        'drag to move my hangar window': 'Glisser pour déplacer Mon Hangar',
        'drag to move flight report': 'Glisser pour déplacer le rapport de vol',
        'drag to move over map / click card to reopen smart dispatch': 'Glisser sur la carte / Cliquer pour rouvrir Smart Dispatch',
        'show all logged flights': 'Afficher tous les vols enregistrés',
        'show flights arriving within 15 minutes of scheduled arrival time': 'Afficher les vols arrivés à moins de 15 min de l\'heure prévue',
        'show flights arriving more than 15 minutes late': 'Afficher les vols arrivés avec plus de 15 min de retard',
        'show flights completed in the last 30 days': 'Afficher les vols effectués ces 30 derniers jours',
        'show flights completed in the last 90 days': 'Afficher les vols effectués ces 90 derniers jours',
        'sync your career stats to the global leaderboard now': 'Synchroniser vos stats carrière sur le classement mondial',
        'global pilot standings ranked by total career points': 'Classement mondial par total de points carrière',
        'highest-scoring single multi-leg rotation per pilot': 'Meilleure rotation multi-étapes par pilote',
        'softest valid touchdown rate per pilot (closest to 0 fpm)': 'Toucher le plus doux par pilote (le plus proche de 0 fpm)',
        'strongest recorded landing crosswind per pilot (kt)': 'Plus fort vent traversier enregistré à l\'atterrissage (kt)',
        'expandable career flight and rotation log': 'Journal dépliable des vols et rotations',
        'piloting quality, personal records, airlines flown, and aircraft fleet': 'Qualité de pilotage, records personnels, compagnies et flotte',
        'installed payware and freeware scenery exploration, visited airports, and full-screen flight map': 'Exploration de vos scènes Payware/Freeware, aéroports visités et carte réseau',
        'pilot callsign, highest points, best rotations, smoothest landings, and crosswind records': 'Indicatif pilote, meilleurs scores, rotations, touchers et vents traversiers',
        'show active aircraft currently enabled in your hangar & dispatch pool': 'Afficher les appareils actifs dans votre Hangar et Dispatch',
        'show only starred favorite aircraft': 'Afficher uniquement vos appareils favoris',
        'show addon aircraft you manually hid from active hangar': 'Afficher les appareils masqués manuellement',
        'browse your msfs 2020/2024 aircraft library and add aircraft to your hangar': 'Parcourir votre bibliothèque MSFS 2020/2024 et ajouter des avions au Hangar',
        'create, edit, and sync your simbrief saved airframes': 'Créer, modifier et synchroniser vos cellules SimBrief',
        'rescan msfs 2020/2024 community, official & streamed packages for flyable aircraft and airline liveries': 'Rescanner Community, Officiel et Streamed pour les appareils et livrées',
        'tick checkbox to include/exclude livery in smart dispatch pool, or click [+] to assign directly to the current dispatch leg': 'Cochez pour inclure/exclure la livrée du Dispatch, ou cliquez [+] pour l\'assigner à l\'étape',
        'active aircraft enabled for smart dispatch': 'Appareils actifs disponibles dans Smart Dispatch',
        'starred favorite aircraft prioritized in smart dispatch': 'Appareils favoris priorisés dans Smart Dispatch',
        'total enabled airline liveries across your active hangar': 'Total de livrées compagnies activées dans votre Hangar',
        'unique real-world airlines represented in your active hangar': 'Compagnies aériennes uniques présentes dans votre Hangar',
        'zoom in': 'Zoom avant',
        'zoom out': 'Zoom arrière',
        'previous slide': 'Diapositive précédente',
        'next slide': 'Diapositive suivante',
        '2d flat map view': 'Vue carte 2D',
        '3d terrestrial globe view': 'Vue globe terrestre 3D',
        'map color & display style': 'Style et couleurs de la carte',
        'toggle day / night solar visualization & time control': 'Activer la visualisation solaire Jour / Nuit',
        'click to resolve scenery conflicts': 'Cliquer pour résoudre les conflits de scènes',
        'active scenery isolation status | click to open dispatch': 'Statut d\'isolation des scènes | Cliquer pour ouvrir Dispatch',
        'route scenery isolation is active | click to restore all isolated sceneries': 'Isolation de route active | Cliquer pour tout restaurer',
        'view flight report': 'Voir le rapport de vol',
        'view rotation report': 'Voir le rapport de rotation',
        'open leg report': 'Ouvrir le rapport d\'étape',
        'open saved performance benchmark html report': 'Ouvrir le rapport HTML de benchmark',
        'click to view landing & flight details': 'Cliquer pour voir les détails d\'atterrissage et de vol',
        'delete flight (click twice to confirm)': 'Supprimer le vol (cliquer deux fois pour confirmer)',
        'click again to permanently delete this flight': 'Cliquer à nouveau pour supprimer définitivement ce vol',
        'compatible aircraft': 'Appareil compatible',
        'installed livery in my hangar': 'Livrée installée dans Mon Hangar',
        'matching livery installed in my hangar': 'Livrée correspondante installée dans Mon Hangar',
        'matching airline livery installed in my hangar': 'Livrée compagnie correspondante installée dans Mon Hangar',
        'matching airline livery installed on this aircraft in my hangar': 'Livrée compagnie installée sur cet appareil dans Mon Hangar',
        'installed livery matches selected aircraft': 'Livrée installée correspondant à l\'appareil sélectionné',
        'your global pilot hub leaderboard callsign (2-24 letters, numbers, _ or -)': 'Votre indicatif pilote sur le classement mondial (2-24 lettres, chiffres, _ ou -)',
        'search airports by icao, iata, name, city, country, or studio (ctrl+k)': 'Rechercher un aéroport par OACI, IATA, nom, ville, pays ou studio (Ctrl+K)',
        'filter logged flights by airport icao, airline, callsign, aircraft or registration': 'Filtrer les vols par OACI, compagnie, indicatif, avion ou immatriculation',
        'filter installed liveries by airline name, icao/iata code, registration, or engine variant': 'Filtrer les livrées par compagnie, code OACI/IATA, immatriculation ou motorisation',
        'search aircraft by name, icao code (a333, a320, b738, c172...), asobo/developer, or airline': 'Rechercher un appareil par nom, code OACI (A320, B738...), éditeur ou compagnie',

        'avg grade': 'Note moy.',
        'live': 'En direct',
        'live:': 'Direct :',
        'target fps (': 'FPS cible (',
        'icao': 'OACI',
        'settings saved successfully.': 'Paramètres enregistrés avec succès.',
        'no open windows to tile.': 'Aucune fenêtre ouverte à organiser.',
        'smart lod locked: msfs autofps is active in background.': 'Smart LOD verrouillé : MSFS AutoFPS est actif en arrière-plan.',

        // Pilot Achievement Badges (24 badges + categories + descriptions)
        'precision': 'Précision',
        'line duty': 'Ligne régulière',
        'challenging': 'Approches techniques',
        'weather & night': 'Météo & Nuit',
        'discovery': 'Découverte',
        'silk touchdown': 'Toucher de soie',
        'land softer than -110 fpm on a stabilized approach': 'Atterrir plus doux que -110 fpm sur une approche stabilisée',
        'centerline laser': 'Laser sur l\'axe',
        'touch down within 1.0 m of runway centerline': 'Toucher à moins de 1,0 m de l\'axe de piste',
        'by the book': 'Dans les règles',
        'complete 5 consecutive stabilized approaches at the 1,000 ft gate': 'Réussir 5 approches stabilisées consécutives au seuil des 1 000 ft',
        'gold standard': 'Standard Or',
        'earn foqa grade s (>= 95%) on 3 flights': 'Obtenir la note FOQA S (>= 95 %) sur 3 vols',
        'slot master': 'Maître du créneau',
        'arrive at gate within +/- 5 min of scheduled sta on 5 flights': 'Arriver en porte à +/- 5 min de l\'heure prévue sur 5 vols',
        'quick turn': 'Escale éclair',
        'complete your first full 2-leg rotation': 'Terminer votre première rotation complète de 2 étapes',
        'three-sector day': 'Journée 3 étapes',
        'complete a full 3-leg rotation': 'Terminer une rotation complète de 3 étapes',
        'four-sector ironman': 'Marathon 4 étapes',
        'complete a full 4-leg rotation': 'Terminer une rotation complète de 4 étapes',
        'line regular': 'Pilote de ligne',
        'log 25 completed flights': 'Enregistrer 25 vols terminés',
        'technical approach': 'Approche technique',
        'land at a cat b challenging airport': 'Atterrir sur un aéroport technique CAT B',
        'special pic qualified': 'Qualifié CDB Spécial',
        'land at a cat c special pic airport (lpma, lowi, lfkc, eglc, sbrj, nzqn)': 'Atterrir sur un aéroport CAT C CDB Spécial (LPMA, LOWI, LFKC, EGLC, SBRJ, NZQN)',
        'terrain & windshear': 'Relief & Cisaillement',
        'land at 5 distinct cat b or cat c airports': 'Atterrir sur 5 aéroports CAT B ou CAT C distincts',
        'mediterranean visuals': 'Visuels Méditerranée',
        'land at 3 distinct tricky med or island airfields (lfkj, lfkc, lfmn, lgsm, lgsk, lytv, licr, lddu, lpma, lxgb)': 'Atterrir sur 3 terrains méditerranéens ou insulaires exigeants (LFKJ, LFKC, LFMN, LGSM, LGSK, LYTV, LICR, LDDU, LPMA, LXGB)',
        'red-eye crew': 'Équipage de nuit',
        'complete 5 night arrivals (night solar elevation < -6 deg)': 'Effectuer 5 arrivées de nuit (élévation solaire < -6°)',
        'rudder work': 'Jeu de palonnier',
        'land safely with >= 15 kt crosswind or >= 22 kt surface wind': 'Atterrir en sécurité avec >= 15 kt de vent traversier ou >= 22 kt au sol',
        'low visibility': 'Faible visibilité',
        'complete 3 approaches in ifr or lifr conditions': 'Effectuer 3 approches en conditions IFR ou LIFR',
        'chasing dusk': 'Chasse au crépuscule',
        'complete 3 sunrise or sunset flights': 'Effectuer 3 vols au lever ou au coucher du soleil',
        'box opener': 'Premier déballage',
        'touch down at a previously unvisited installed payware airport': 'Atterrir sur un aéroport Payware installé jamais visité',
        'library explorer': 'Explorateur scènes',
        'visit 10 distinct installed payware airports': 'Visiter 10 aéroports Payware installés distincts',
        'addon connoisseur': 'Connaisseur Addons',
        'visit 25 distinct installed payware airports': 'Visiter 25 aéroports Payware installés distincts',
        'border crosser': 'Passeur de frontières',
        'land in 10 distinct countries': 'Atterrir dans 10 pays distincts',
        'multi-rated': 'Multi-qualifié',
        'log flights across 3 different aircraft types': 'Enregistrer des vols sur 3 types d\'appareils différents',
        'good airman decision': 'Sage décision pilote',
        'execute a safe go-around instead of forcing an unstable approach, then land safely': 'Effectuer une remise de gaz sûre plutôt que forcer une approche instable, puis atterrir en sécurité',
        'into the dark abyss': 'Dans l\'abîme nocturne',
        'land at a cat c special pic airport at night with grade a or s': 'Atterrir de nuit sur un aéroport CAT C CDB Spécial avec une note A ou S',
        'secret airman badge': 'Badge pilote secret',
        'secret badge': 'Badge secret',
        'pride is temporary; airmanship is forever.': 'La fierté est éphémère ; le sens de l\'air est éternel.',
        'special pic qualification meets civil night.': 'La qualification CDB Spécial rencontre la nuit civile.',

        // Placeholders
        'filter by icao, airline, aircraft...': 'Filtrer par OACI, compagnie, avion...',
        'filter liveries...': 'Filtrer les livrées...',
        'search aircraft or airline...': 'Rechercher un appareil ou une compagnie...',
        'search operating airline, icao or iata...': 'Rechercher compagnie, OACI ou IATA...',
        'search operating airline on this route (name, icao or iata)...': 'Rechercher compagnie sur cette route (nom, OACI ou IATA)...',
        'search icao, airport, creator or folder...': 'Rechercher OACI, aéroport, créateur ou dossier...',
        'search icao, airport, or studio...': 'Rechercher OACI, aéroport ou studio...',
        'search msfs library (e.g. asobo a330)...': 'Rechercher dans la bibliothèque MSFS (ex. Asobo A330)...',
        'enter profile name (e.g. balanced airliner)...': 'Nom du profil (ex. Liner Équilibré)...',
        'enter profile name (e.g. vr pimax liner)...': 'Nom du profil (ex. VR Pimax Liner)...',
        'describe the steps that led to the incident, observed behavior, or expectations...': 'Décrivez les étapes ayant conduit à l\'incident, le comportement observé...',
        'filter by icao, package folder, vendor or reason...': 'Filtrer par OACI, dossier, éditeur ou motif...',
        'click \'pin airports on map\' then click airport stars (ex: kjfk, lfpg)': 'Cliquez sur « Épingler sur la carte » puis sur les étoiles (ex. KJFK, LFPG)',
        'ex: 123456 or pilot_name': 'Ex. : 123456 ou NOM_PILOTE',
        'e.g. capt_kestrel': 'ex. Capt_Kestrel'
    };

    // -------------------------------------------------------------------------
    // 2. PARAMETRIC REGEX RULES (dynamic numbers, ICAOs, paths, counts, etc.)
    // -------------------------------------------------------------------------
    const REGEX_RULES = [
        // Dispatch Departure Locked Banner & Hints
        [/^Departure\s+([A-Z0-9]{3,4})\s+locked\s*\|\s*Click any highlighted destination on the map,\s*type ICAO,\s*or Generate Random Rotation$/i,
            'Départ $1 verrouillé | Cliquez sur une destination sur la carte, tapez un OACI ou générez une rotation aléatoire'],
        [/^Departure\s+([A-Z0-9]{3,4})\s+locked$/i, 'Départ $1 verrouillé'],
        [/^OR FROM\s+([A-Z0-9]{3,4})$/i, 'OU DEPUIS $1'],
        [/^Launch GateFinder\s*\((.+)\)$/i, 'Lancer GateFinder ($1)'],
        [/^GateFinder is currently running\s*\((.+)\)$/i, 'GateFinder est en cours d\'exécution ($1)'],
        [/^GateFinder is currently running$/i, 'GateFinder est en cours d\'exécution'],
        [/^Not detected locally\s*\|\s*click Browse\.\.\.\s*to locate GateFinder\.exe$/i, 'Non détecté localement | cliquez sur Parcourir... pour localiser GateFinder.exe'],
        [/^TARGET\s+([0-9:]+Z?)$/i, 'CIBLE $1'],
        [/^REAL\s+([0-9:\-]+Z?)$/i, 'RÉEL $1'],
        [/^(\d+)\s+LEG\s+(.+)$/i, '$1 ÉTAPE $2'],
        [/^(\d+)\s+LEGS\s+(.+)$/i, '$1 ÉTAPES $2'],
        [/^(\d+)\s+LEG$/i, '$1 ÉTAPE'],
        [/^(\d+)\s+LEGS$/i, '$1 ÉTAPES'],
        [/^LEG\s+(\d+)$/i, 'ÉTAPE $1'],
        [/^Leg\s+(\d+)\s+completed\s*\(read-only recap\)(.*)$/i, 'Étape $1 terminée (récapitulatif lecture seule)$2'],
        [/^Remove Leg\s+(\d+)\s+and reset Dispatch route$/i, 'Supprimer l\'étape $1 et réinitialiser la route'],
        [/^Remove Leg\s+(\d+)$/i, 'Supprimer l\'étape $1'],
        [/^BACK TO ACTIVE LEG\s*\(L(\d+)\)$/i, 'RETOUR ÉTAPE ACTIVE (É$1)'],
        [/^OPEN SIMBRIEF\s*\(L(\d+)\)$/i, 'OUVRIR SIMBRIEF (É$1)'],
        [/^Open SimBrief Dispatch Modal on Active Leg\s+(\d+)$/i, 'Ouvrir le Dispatch SimBrief sur l\'étape active $1'],
        [/^(\d+)\s*\/\s*(\d+)\s+GENERATED$/i, '$1/$2 GÉNÉRÉ'],
        [/^(\d+)\s+of\s+(\d+)\s+legs?\s+generated\s*\|\s*click to generate silently or edit SimBrief OFP$/i, '$1 sur $2 étape(s) générée(s) | cliquer pour générer ou modifier l\'OFP SimBrief'],
        [/^DIRECT\s*\((\d+)\)$/i, 'DIRECT ($1)'],
        [/^CORRIDOR\s*\((\d+)\)$/i, 'COULOIR ($1)'],
        [/^([-+]?[\d.,]+)\s*GB RAM\s*\/\s*([-+]?[\d.,]+)\s*MB VRAM$/i, '$1 Go RAM / $2 Mo VRAM'],
        [/^([-+]?[\d.,]+)\s*GB RAM\s*\/\s*([-+]?[\d.,]+)\s*GB VRAM$/i, '$1 Go RAM / $2 Go VRAM'],
        [/^EST\.\s*RAM SAVED:\s*([\d.,]+)\s*GB$/i, 'RAM ÉCONOMISÉE EST. : $1 Go'],
        [/^SIMBRIEF OFP LOADED(.*)$/i, 'OFP SIMBRIEF CHARGÉ$1'],
        [/^All\s+(\d+)\s+legs of this rotation are already logged\.\s*Clear this rotation from Dispatch and the floating widget\?$/i,
            'Les $1 étapes de cette rotation sont déjà enregistrées. Effacer cette rotation du Dispatch et du widget flottant ?'],
        [/^Your\s+(\d+)\s+logged\s+legs?,\s*FOQA scores,\s*and earned career points remain safely preserved in PILOT HUB\.$/i,
            'Vos $1 étape(s) enregistrée(s), scores FOQA et points carrière restent sauvegardés dans le PILOT HUB.'],
        [/^Total\s+(\d+)-leg rotation block\s*\+\s*(\d+)\s*min gate turnarounds$/i,
            'Temps bloc total de la rotation ($1 étapes) + escales de $2 min'],

        // Pilot Hub & Passport dynamic counters
        [/^LIVE\s+(\d+)\s+PILOTS?$/i, function (_, n) { return 'EN DIRECT · ' + n + (Number(n) > 1 ? ' PILOTES' : ' PILOTE'); }],
        [/^Cabin smoothness\s+(.+)$/i, 'Douceur cabine $1'],
        [/^(\d+)\s+rotation\s+completed$/i, '$1 rotation terminée'],
        [/^(\d+)\s+rotations\s+completed$/i, '$1 rotations terminées'],
        [/^Avg\s+(.+)\s+per leg$/i, 'Moy. $1 / étape'],
        [/^(\d+)\s+airports?$/i, '$1 aéroports'],
        [/^(\d+)\s+countr(?:y|ies)$/i, '$1 pays'],
        [/^(\d+)\s+routes?$/i, '$1 routes'],
        [/^(\d+)\s+AIRLINES?$/i, '$1 COMPAGNIES'],
        [/^(\d+)\s+OPERATING AIRLINES?$/i, '$1 COMPAGNIES OPÉRANTES'],
        [/^(\d+)\s+RUNWAYS?$/i, '$1 PISTES'],
        [/^(\d+)\s+LANDINGS?$/i, '$1 ATTERRISSAGES'],
        [/^(\d+)\s+SCENERIES$/i, '$1 SCÈNES'],
        [/^\+(\d+)\s+SCENERIES$/i, '+$1 SCÈNES'],
        [/^(\d+)\s+Sceneries$/i, '$1 scènes'],
        [/^(\d+)\s+Airlines$/i, '$1 compagnies'],
        [/^(\d+)\s+Variants?$/i, '$1 variante(s)'],
        [/^(\d+)\s+addons? disabled$/i, '$1 addons désactivés'],
        [/^(\d+)\s+scener(?:y|ies) isolated$/i, '$1 scène(s) isolée(s)'],
        [/^(\d+)\s+unapplied changes?$/i, '$1 modification(s) en attente'],
        [/^(\d+)\s+CHANGES?$/i, '$1 MODIFS'],
        [/^(\d+)\s*\/\s*(\d+)\s+FLOWN$/i, '$1/$2 VOLÉS'],
        [/^(\d+)\s*\/\s*(\d+)\s+COMPLETE$/i, '$1/$2 TERMINÉS'],
        [/^(\d+)\s*\/\s*(\d+)\s+UNLOCKED$/i, '$1 / $2 DÉBLOQUÉS'],
        [/^MOST VISITED AIRPORTS\s*\((\d+)\)$/i, 'AÉROPORTS LES PLUS VISITÉS ($1)'],
        [/^UNVISITED PAYWARE\s*\((\d+)\)$/i, 'PAYWARE NON VISITÉS ($1)'],
        [/^UNVISITED FREEWARE\s*\((\d+)\)$/i, 'FREEWARE NON VISITÉS ($1)'],
        [/^PASSPORT\s*\|\s*(\d+)\s+COUNTR(?:Y|IES)\s+VISITED(.*)$/i, 'PASSEPORT | $1 PAYS VISITÉS$2'],
        [/^PILOT LOGBOOK MAP\s*·\s*(\d+)\s+Flights?\s*·\s*(\d+)\s+Airports?$/i, 'CARTE DU CARNET DE VOL · $1 Vols · $2 Aéroports'],
        [/^(\d+)\s+Regions Active$/i, '$1 régions actives'],
        [/^Plan a flight departing from\s+([A-Z0-9]{3,4})$/i, 'Planifier un vol au départ de $1'],
        [/^Plan a flight arriving at\s+([A-Z0-9]{3,4})$/i, 'Planifier un vol à destination de $1'],
        [/^Click to inspect\s+([A-Z0-9]{3,4})\s+on map$/i, 'Cliquer pour inspecter $1 sur la carte'],
        [/^Click to expand\s+(\d+)\s+rotation legs$/i, 'Cliquer pour déplier les $1 étapes de la rotation'],
        [/^Click to collapse\s+(\d+)\s+rotation legs$/i, 'Cliquer pour replier les $1 étapes de la rotation'],
        [/^Activate\s+(.+)\s+from MSFS Library and assign to this flight$/i, 'Activer $1 depuis la bibliothèque MSFS et l\'assigner à ce vol'],
        [/^Activate\s+(.+)\s+from MSFS Library and select it for Dispatch$/i, 'Activer $1 depuis la bibliothèque MSFS et le sélectionner pour Dispatch'],
        [/^Unhide\s+(.+)\s+and assign to this flight$/i, 'Réafficher $1 et l\'assigner à ce vol'],

        // Smart LOD & Performance dynamic labels
        [/^Target FPS\s*\(([^)]+)\)$/i, 'FPS cible ($1)'],
        [/^Floor LOD:\s*(\d+)$/i, 'LOD Sol : $1'],
        [/^Cruise LOD:\s*(\d+)$/i, 'LOD Croisière : $1'],
        [/^Showing\s+(\d+)\s+installed custom sceneries\s*•\s*Tip:\s*Entering a Price > 0 automatically sets an addon to PAYWARE\.$/i,
            'Affichage de $1 scènes personnalisées installées • Astuce : saisir un prix > 0 passe automatiquement la scène en PAYWARE.'],
        [/^([0-9.]+)★\s+Minimum$/i, '$1★ minimum'],
        [/^([0-9.]+)★\s+Only$/i, '$1★ uniquement'],
        [/^Page\s+(\d+)$/i, 'Page $1'],
        [/^Routes\s*\((\d+)\)$/i, 'Routes ($1)'],
        [/^No airport matching\b/i, 'Aucun aéroport correspondant à'],
        [/^No destination matching\b/i, 'Aucune destination correspondant à'],
        [/^No operating airline on\b/i, 'Aucune compagnie opérant sur'],
        [/^No scheduled commercial airlines recorded on\b/i, 'Aucune compagnie commerciale enregistrée sur'],
        [/^Not Installed:/i, 'Non installé :'],
        [/^Results for\s+"(.+)"$/i, 'Résultats pour « $1 »'],
        [/^\+\s*ADD AIRCRAFT FROM MSFS LIBRARY\s*\((\d+)\)$/i, '+ AJOUTER UN AVION DE LA BIBLIOTHÈQUE MSFS ($1)'],
        [/^Synced\s+(\d+)\s+SimBrief Saved Airframe\(s\)\s*\|\s*registrations matched automatically!$/i, '$1 cellule(s) SimBrief synchronisée(s) | immatriculations associées automatiquement !'],
        // v2.0.1 live Dispatch operational strings
        [/^Target Pushback\s+([0-9:]+Z?)\s*\(in\s+(\d+)m\)$/i, 'Repoussage cible $1 (dans $2 min)'],
        [/^Target Pushback\s+([0-9:]+Z?)\s*\(OVERDUE\s*\+(\d+)m\)$/i, 'Repoussage cible $1 (RETARD +$2 min)'],
        [/^Target Pushback\s+([0-9:]+Z?)(.*)$/i, 'Repoussage cible $1$2'],
        [/^Est\.\s*Gate\s+([0-9:]+Z?)\s*\(([\d.,]+)\s*NM\)$/i, 'Porte est. $1 ($2 NM)'],
        [/^Est\.\s*Gate\s+([0-9:]+Z?)(.*)$/i, 'Porte est. $1$2'],
        [/^Isolation active\s*\|\s*(\d+)\s+kept,\s*(\d+)\s+isolated$/i, 'Isolation active | $1 gardées, $2 isolées'],
        [/^SIMBRIEF\s*\((\d+)\/(\d+)\s*-\s*L(\d+)\s+ACTIVE\)$/i, 'SIMBRIEF ($1/$2 - É$3 ACTIF)'],
        [/^Clock synced to MSFS simulator time\s*\(([^)]+)\)$/i, 'Horloge synchronisée sur l\'heure du simulateur ($1)'],
        [/^Scheduled STD\s+([0-9:]+Z?)\s*·\s*Actual OUT\s+([0-9:]+Z?)\s*\(clock locked\)$/i, 'STD prévu $1 · OUT réel $2 (horloge verrouillée)']
    ];

    // -------------------------------------------------------------------------
    // 3. TRANSLATION ENGINE (Pure, Fast, Case-Aware, Lossless FR <-> EN)
    // -------------------------------------------------------------------------
    let _active = false;
    let _mutating = false;
    let _observer = null;
    let _sweepTimer = null;

    const _origText = new WeakMap();        // TextNode -> original EN string
    const _origTitle = new WeakMap();       // Element  -> original EN title
    const _origPlaceholder = new WeakMap(); // Element  -> original EN placeholder
    const _trackedTextNodes = new Set();
    const _trackedTitleEls = new Set();
    const _trackedPlaceholderEls = new Set();

    function applyCaseHint(src, fr) {
        if (!src || !fr) return fr;
        const letters = src.replace(/[^A-Za-zÀ-ÿ]/g, '');
        if (letters.length >= 2 && letters === letters.toUpperCase()) {
            return fr.toUpperCase();
        }
        return fr;
    }

    function translateSingleSegment(trimmed) {
        if (!trimmed || trimmed.length > 360) return trimmed;
        // Skip pure punctuation/numbers or file paths / URLs
        if (/^[0-9.:/+\-–—%°$€£*×✕✓→←⇄\s]+$/.test(trimmed)) return trimmed;
        if (/^(?:[A-Z]:\\|https?:\/\/|%APPDATA%)/i.test(trimmed)) return trimmed;

        const norm = trimmed.replace(/\s+/g, ' ');
        const low = norm.toLowerCase();
        // 1. Always check curated EXACT_FR dictionary first (catches 4-letter UI words like KEEP, OPEN, EDIT, INFO, ON-TIME!)
        if (Object.prototype.hasOwnProperty.call(EXACT_FR, low)) {
            return applyCaseHint(norm, EXACT_FR[low]);
        }

        // 2. Check parametric regex rules (catches LEG 1, TARGET 17:04Z, OR FROM LIRQ, Launch GateFinder (...), etc.)
        for (let i = 0; i < REGEX_RULES.length; i++) {
            const rule = REGEX_RULES[i];
            if (rule[0].test(norm)) {
                return norm.replace(rule[0], rule[1]);
            }
        }
        return trimmed;
    }

    function translateText(raw) {
        if (!_active || typeof raw !== 'string') return raw;
        const m = raw.match(/^(\s*)([\s\S]*?)(\s*)$/);
        if (!m || !m[2]) return raw;
        const lead = m[1];
        const core = m[2];
        const trail = m[3];

        // 1. Direct full-string translation
        const direct = translateSingleSegment(core);
        if (direct !== core) {
            return lead + direct + trail;
        }

        // 2. Multi-line translation (e.g. tooltip with newline: "Launch GateFinder\n(D:\GateFinder\...)")
        if (core.includes('\n')) {
            const lines = core.split('\n');
            let changed = false;
            const outLines = lines.map(function (ln) {
                const tLn = translateText(ln);
                if (tLn !== ln) changed = true;
                return tLn;
            });
            if (changed) return lead + outLines.join('\n') + trail;
        }

        // 3. Pipe-separated compound strings ("A | B")
        if (core.includes(' | ')) {
            const parts = core.split(' | ');
            let changed = false;
            const outParts = parts.map(function (part) {
                const tPart = translateSingleSegment(part.trim());
                if (tPart !== part.trim()) changed = true;
                return tPart;
            });
            if (changed) return lead + outParts.join(' | ') + trail;
        }

        return raw;
    }

    function shouldSkipElement(el) {
        if (!el || el.nodeType !== 1) return true;
        const tag = el.tagName;
        if (tag === 'SCRIPT' || tag === 'STYLE' || tag === 'SVG' || tag === 'NOSCRIPT' || tag === 'CODE' || tag === 'PRE') {
            return true;
        }
        if (el.hasAttribute && el.hasAttribute('data-sx-fr-skip')) return true;
        return false;
    }

    function processElementAttrs(el) {
        if (shouldSkipElement(el)) return;

        // Placeholder attribute
        if (el.hasAttribute('placeholder') && !el.hasAttribute('data-i18n-placeholder')) {
            const curP = el.getAttribute('placeholder');
            if (curP) {
                if (!_origPlaceholder.has(el)) {
                    const trP = translateText(curP);
                    if (trP !== curP) {
                        _origPlaceholder.set(el, curP);
                        _trackedPlaceholderEls.add(el);
                        el.setAttribute('placeholder', trP);
                    }
                } else {
                    const saved = _origPlaceholder.get(el);
                    const expected = translateText(saved);
                    if (curP !== expected) {
                        const trNew = translateText(curP);
                        if (trNew !== curP) {
                            _origPlaceholder.set(el, curP);
                            _trackedPlaceholderEls.add(el);
                            el.setAttribute('placeholder', trNew);
                        }
                    } else {
                        _trackedPlaceholderEls.add(el);
                    }
                }
            }
        }

        // Title attribute (when not managed by data-i18n-title)
        if (el.hasAttribute('title') && !el.hasAttribute('data-i18n-title')) {
            const curT = el.getAttribute('title');
            if (curT) {
                if (!_origTitle.has(el)) {
                    const trT = translateText(curT);
                    if (trT !== curT) {
                        _origTitle.set(el, curT);
                        _trackedTitleEls.add(el);
                        el.setAttribute('title', trT);
                    }
                } else {
                    const saved = _origTitle.get(el);
                    const expected = translateText(saved);
                    if (curT !== expected) {
                        const trNew = translateText(curT);
                        if (trNew !== curT) {
                            _origTitle.set(el, curT);
                            _trackedTitleEls.add(el);
                            el.setAttribute('title', trNew);
                        }
                    } else {
                        _trackedTitleEls.add(el);
                    }
                }
            }
        }
    }

    function processTextNode(node) {
        if (!node || node.nodeType !== 3) return;
        const parent = node.parentElement;
        if (!parent || shouldSkipElement(parent)) return;
        // Skip elements directly managed by data-i18n (locales.js already translated them!)
        if (parent.hasAttribute('data-i18n')) return;
        // Skip raw METAR / airport / city / airline / map Leaflet attribution containers
        if (parent.closest && parent.closest('.leaflet-pane, .leaflet-control-attribution, #radial-details-wx-raw')) return;

        const val = node.nodeValue;
        if (!val || !/[A-Za-z]{2,}/.test(val)) return;

        if (_origText.has(node)) {
            const saved = _origText.get(node);
            const expected = translateText(saved);
            if (val === expected) {
                _trackedTextNodes.add(node);
                return;
            }
            // Text node was mutated by app JS with new English text (or restored after FR->EN->FR)
            const trNew = translateText(val);
            if (trNew !== val) {
                _origText.set(node, val);
                _trackedTextNodes.add(node);
                node.nodeValue = trNew;
            }
            return;
        }

        const translated = translateText(val);
        if (translated !== val) {
            _origText.set(node, val);
            _trackedTextNodes.add(node);
            node.nodeValue = translated;
        }
    }

    function applyToRoot(root) {
        if (!_active || !root) return;
        _mutating = true;
        try {
            if (root.nodeType === 3) {
                processTextNode(root);
                return;
            }
            if (root.nodeType === 1) {
                if (shouldSkipElement(root)) return;
                processElementAttrs(root);
            }
            const walker = document.createTreeWalker(
                root,
                NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT,
                {
                    acceptNode: function (n) {
                        if (n.nodeType === 1 && shouldSkipElement(n)) {
                            return NodeFilter.FILTER_REJECT;
                        }
                        return NodeFilter.FILTER_ACCEPT;
                    }
                }
            );
            let cur;
            while ((cur = walker.nextNode())) {
                if (cur.nodeType === 1) {
                    processElementAttrs(cur);
                } else if (cur.nodeType === 3) {
                    processTextNode(cur);
                }
            }
        } finally {
            if (_observer) {
                try { _observer.takeRecords(); } catch (e) {}
            }
            _mutating = false;
        }
    }

    function restoreAll() {
        _mutating = true;
        try {
            _trackedTextNodes.forEach(function (node) {
                if (node && node.isConnected && _origText.has(node)) {
                    const parent = node.parentElement;
                    if (!parent || !parent.hasAttribute('data-i18n')) {
                        node.nodeValue = _origText.get(node);
                    }
                }
            });
            _trackedTextNodes.clear();

            _trackedTitleEls.forEach(function (el) {
                if (el && el.isConnected && _origTitle.has(el) && !el.hasAttribute('data-i18n-title')) {
                    el.setAttribute('title', _origTitle.get(el));
                }
            });
            _trackedTitleEls.clear();

            _trackedPlaceholderEls.forEach(function (el) {
                if (el && el.isConnected && _origPlaceholder.has(el) && !el.hasAttribute('data-i18n-placeholder')) {
                    el.setAttribute('placeholder', _origPlaceholder.get(el));
                }
            });
            _trackedPlaceholderEls.clear();
        } finally {
            if (_observer) {
                try { _observer.takeRecords(); } catch (e) {}
            }
            _mutating = false;
        }
    }

    function ensureObserver() {
        if (_observer || typeof MutationObserver === 'undefined' || !document.body) return;

        function flushNodesImmediate(nodes) {
            if (!_active || !nodes || nodes.size === 0) return;
            const batch = Array.from(nodes);
            for (let i = 0; i < batch.length; i++) {
                const n = batch[i];
                if (!n || !n.isConnected) continue;
                // Skip if an ancestor is already queued in this exact batch (avoids redundant walks)
                let covered = false;
                let p = n.parentNode;
                while (p) {
                    if (nodes.has(p)) { covered = true; break; }
                    p = p.parentNode;
                }
                if (!covered) {
                    applyToRoot(n);
                }
            }
        }

        // v2.0.1: Translate mutated DOM nodes IMMEDIATELY inside the MutationObserver microtask
        // (strictly BEFORE browser layout & paint) — eliminates the 25ms English->French layout jump ("tic")
        // on Smart Dispatch, Mini-Widget, MSFS Graphics, Smart LOD, and Telemetry periodic ticks!
        _observer = new MutationObserver(function (mutations) {
            if (!_active || _mutating) return;
            const immediateNodes = new Set();
            for (let i = 0; i < mutations.length; i++) {
                const m = mutations[i];
                if (m.type === 'childList') {
                    for (let j = 0; j < m.addedNodes.length; j++) {
                        immediateNodes.add(m.addedNodes[j]);
                    }
                } else if (m.type === 'characterData') {
                    immediateNodes.add(m.target);
                } else if (m.type === 'attributes') {
                    immediateNodes.add(m.target);
                }
            }
            if (immediateNodes.size > 0) {
                flushNodesImmediate(immediateNodes);
            }
        });

        _observer.observe(document.body, {
            childList: true,
            subtree: true,
            characterData: true,
            attributes: true,
            attributeFilter: ['title', 'placeholder']
        });
    }

    function disconnectObserver() {
        if (_sweepTimer) {
            clearTimeout(_sweepTimer);
            _sweepTimer = null;
        }
        if (_observer) {
            _observer.disconnect();
            _observer = null;
        }
    }

    function setLanguage(lang) {
        const isFr = String(lang || 'en').toLowerCase().trim().startsWith('fr');
        if (isFr) {
            _active = true;
            if (document.body) {
                applyToRoot(document.body);
                ensureObserver();
                setTimeout(function () {
                    if (_active && document.body) applyToRoot(document.body);
                }, 80);
            }
        } else {
            _active = false;
            disconnectObserver();
            restoreAll();
        }
    }

    window.sxFrTranslator = {
        isActive: function () { return _active; },
        translateText: translateText,
        applyToRoot: applyToRoot,
        restoreAll: restoreAll,
        setLanguage: setLanguage
    };

    // Sync immediately if locales.js already initialized currentLang before DOMContentLoaded
    document.addEventListener('DOMContentLoaded', function () {
        if (typeof currentLang !== 'undefined' && String(currentLang).toLowerCase().startsWith('fr')) {
            setLanguage('fr');
        }
    });
})();
