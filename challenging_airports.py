"""
Scenery X 2.0 — Curated Global EASA Category B/C & FAA OpSpec C050 Challenging Airports Database.
Airline-realistic commercial & regional airports with terrain, circling, steep approach,
short runway, high elevation, or severe windshear operational complexity.
"""

from typing import Dict, List, Optional, Set

CAT_C_META = {
    "tier": "CAT_C",
    "label": "CAT C BRIEF",
    "pts_arr": 45,
    "pts_dep": 20,
}

CAT_B_META = {
    "tier": "CAT_B",
    "label": "CAT B / TECH APP",
    "pts_arr": 35,
    "pts_dep": 20,
}

# ==============================================================================
# MINI-BATCH 15P: STRICT ROLE-AWARE DEP vs ARR OPERATIONAL TAG TAXONOMY
# ==============================================================================
# DEPARTURE-ONLY operational sets (NEVER emitted on ARR)
DEP_TERRAIN_SID_AIRPORTS: Set[str] = {
    "LOWI", "LSZS", "LSGS", "VQPR", "VNKT", "VNLK", "SEQM", "SPZO", "SLLP",
    "ZULS", "ZUNZ", "ZUDC", "LFLB", "LFKC", "LFKJ", "LFKB", "NZQN", "KASE",
    "KEGE", "KTEX", "KJAC", "KTVL", "KMMH", "PAJN", "PAKT", "PADQ", "LYTV",
    "BIAR", "BIIS", "ENOV", "ENSH", "ENSB", "BGBW", "BGSF", "MHTG", "SKBG",
    "SKMD", "SKPS", "MGGT", "LIPB", "LOWS", "LSZA", "LDDU", "LDSP", "ENTC",
    "ENEV", "ENAT", "ENML", "SAWH", "SCBA", "SCEL", "RJOO", "RJNT", "MMMX",
    "TNCM", "LFLJ",
}

DEP_SHORT_RWY_AIRPORTS: Set[str] = {
    "SBRJ", "EGLC", "KEYW", "LGSR", "LGSK", "LGSM", "LGMK", "TNCM", "TFFJ",
    "TNCS", "LXGB", "BIIS", "ENSH", "BGJN", "LPFL", "LPPI", "LPSJ", "LPCR",
    "MHTG", "SKMD", "SBSP", "PADU", "VNLK", "LSZA", "GCGM", "GCHI", "LESO",
    "LECO", "EGPB", "EGJJ", "KBUR", "NZWN", "LFLJ",
}

HIGH_ALT_AIRPORTS: Set[str] = {
    "MMMX", "SKBO", "FAOR", "KDEN", "SPZO", "SLLP", "SEQM", "ZULS", "ZUNZ",
    "ZUDC", "VQPR", "VNKT", "VNLK", "LSZS", "KASE", "KEGE", "KTEX", "KJAC",
    "KTVL", "KMMH", "KFLG", "KABQ", "KSLC", "MGGT", "SKPS",
}

DEP_NOISE_ABATE_AIRPORTS: Set[str] = {
    "EGLC", "KSNA", "EHAM", "EDDF", "RJTT", "LFPO", "LSZH", "EGLL", "LOWW",
    "LFMN", "LIRN", "KBUR", "KSAN", "KDCA", "KJFK", "KLGA", "EBBR", "LIML",
    "LEMD", "LPPT",
}

# ARRIVAL-ONLY operational sets (NEVER emitted on DEP)
ARR_STEEP_APP_AIRPORTS: Set[str] = {
    "EGLC", "LSZA", "LFLJ", "LFLB", "LSGS", "TFFJ", "VNLK",
}

ARR_SHORT_LDG_AIRPORTS: Set[str] = set(DEP_SHORT_RWY_AIRPORTS)


def normalize_runway_ident(raw_rwy: Optional[str]) -> str:
    """Normalizes runway designators (e.g. 'RWY 7R', '07R', '25l') into canonical '07R' / '25L'."""
    s = str(raw_rwy or "").strip().upper()
    if not s:
        return ""
    for pref in ("RWY ", "RWY", "RUNWAY "):
        if s.startswith(pref):
            s = s[len(pref):].strip()
    s = s.replace(" ", "")
    if not s:
        return ""
    # Pad single-digit runway numbers: '7R' -> '07R', '5' -> '05'
    num_part = ""
    suf_part = ""
    for ch in s:
        if ch.isdigit() and not suf_part:
            num_part += ch
        else:
            suf_part += ch
    if num_part and len(num_part) == 1:
        num_part = "0" + num_part
    if num_part:
        return f"{num_part}{suf_part}"
    return s


def _c(reason: str, tech_runways: Optional[List[str]] = None) -> Dict[str, object]:
    d: Dict[str, object] = {**CAT_C_META, "reason": reason}
    if tech_runways:
        d["tech_runways"] = [normalize_runway_ident(r) for r in tech_runways if normalize_runway_ident(r)]
    return d


def _b(reason: str, tech_runways: Optional[List[str]] = None) -> Dict[str, object]:
    d: Dict[str, object] = {**CAT_B_META, "reason": reason}
    if tech_runways:
        d["tech_runways"] = [normalize_runway_ident(r) for r in tech_runways if normalize_runway_ident(r)]
    return d


# Curated ~137 airline & regional challenging airports worldwide (strictly 4-letter ICAO codes)
CHALLENGING_AIRPORTS: Dict[str, Dict[str, object]] = {
    # ==========================================================================
    # CATEGORY C — SPECIAL PIC QUALIFICATION (+350 PTS ARR / +120 PTS DEP)
    # ==========================================================================
    # Europe / Mediterranean / North Atlantic
    "LPMA": _c("Madeira Funchal: Rwy 05 curved visual approach, coastal cliffs & severe windshear"),
    "LOWI": _c("Innsbruck: Steep alpine valley RNP/circling approach & high missed-approach terrain"),
    "LFKC": _c("Calvi Sainte-Catherine: Rwy 36 mountain cirque visual turn & strong coastal turbulence"),
    "LFLB": _c("Chambery: Steep 4.46 deg alpine valley glidepath & lake/ridge missed approach"),
    "EGLC": _c("London City: Certified 5.5 deg steep approach & short 1,508m urban dockland runway"),
    "LXGB": _c("Gibraltar: Rock of Gibraltar severe rotor turbulence & short 1,777m crosswind strip"),
    "LGSM": _c("Samos: Tight low-altitude visual turn onto Rwy 09 between mountain ridge & sea", tech_runways=["09"]),
    "LGSK": _c("Skiathos: Short narrow 1,628m coastal strip with displaced threshold & downdrafts"),
    "LYTV": _c("Tivat: Bay of Kotor tight mountain circling & steep terrain on missed approach"),
    "LSGS": _c("Sion: Deep Rhone alpine valley with 6 deg steep IGS/RNP approach & high ridges"),
    "LSZS": _c("Samedan St. Moritz: 5,600 ft high-elevation alpine valley visual operations"),
    "BIAR": _c("Akureyri: Narrow Icelandic fjord approach with surrounding peaks & windshear"),
    "BIIS": _c("Isafjordur: Extreme fjord canyon 180 deg visual U-turn onto short 1,400m runway"),
    "ENOV": _c("Orsta-Volda Hovden: Steep Norwegian fjord terrain & offset localizer approach"),
    "ENSH": _c("Svolvaer: Lofoten islands short coastal strip with steep peaks & severe rotors"),
    "ENKB": _c("Kristiansund Kvernberget: Steep coastal terrain, strong North Sea gales & windshear"),
    "ENSB": _c("Svalbard Longyear: High-Arctic polar terrain, snow/icing & steep mountain circling"),
    "EKVG": _c("Vagar Faroe Islands: Steep Atlantic cliffs, severe windshear & rapidly shifting fog"),
    "BGBW": _c("Narsarsuaq: Narrow Greenlandic glacial fjord visual approach & katabatic gusts"),
    "BGSF": _c("Kangerlussuaq: Deep Arctic fjord valley & steep terrain clearance constraints"),
    "BGJN": _c("Ilulissat: Short Greenlandic coastal strip with Arctic winds & ice-fjord fog"),
    "LPFL": _c("Flores Azores: Short 1,481m volcanic cliff runway & fierce mid-Atlantic crosswinds"),
    "LPPI": _c("Pico Azores: Mount Pico lee turbulence & exposed volcanic plateau crosswinds"),
    "LPSJ": _c("Sao Jorge Azores: Narrow cliff-top ridge runway with severe mechanical windshear"),

    # Americas & Caribbean
    "MHTG": _c("Tegucigalpa Toncontin: Infamous low-level mountain circling onto short high-alt runway"),
    "SEQM": _c("Quito Mariscal Sucre: 7,910 ft Andean plateau with high density altitude & terrain"),
    "SPZO": _c("Cusco: 10,860 ft tight Andean valley RNP approach with one-way terrain constraints"),
    "SLLP": _c("La Paz El Alto: 13,325 ft extreme altitude operations & severe climb-gradient limits"),
    "SKBG": _c("Bucaramanga Palonegro: Mountain-top mesa runway with steep drop-offs & windshear"),
    "SKMD": _c("Medellin Olaya Herrera: Deep urban Andean valley visual maneuvers & short strip"),
    "SKPS": _c("Pasto Antonio Narino: High Andean plateau mesa with steep ravines & severe turbulence"),
    "SBRJ": _c("Rio Santos Dumont: Sugar Loaf tight visual turn onto short 1,323m bay runway"),
    "SBSP": _c("Sao Paulo Congonhas: Short urban hilltop plateau runway requiring precise touchdown"),
    "KASE": _c("Aspen Pitkin County: 7,838 ft one-way steep valley approach & complex missed climb"),
    "KEGE": _c("Eagle County Vail: High-altitude Rocky Mountain valley RNP & steep departure gradients"),
    "KTEX": _c("Telluride: 9,070 ft narrow box-canyon mesa with severe mountain-wave turbulence"),
    "KJAC": _c("Jackson Hole: 6,451 ft Teton mountain basin & short runway snow/braking operations"),
    "PAJN": _c("Juneau: Narrow Gastineau Channel RNP AR curves between steep Alaskan glaciers"),
    "PADQ": _c("Kodiak: Mountain-ringed bay with fierce Aleutian crosswinds & lee rotors"),
    "PADU": _c("Unalaska Dutch Harbor: Steep volcanic cliffs, short 1,372m strip & Bering Sea gales"),
    "PAKT": _c("Ketchikan: Narrow coastal Tongass Narrows corridor with heavy rain & terrain"),
    "MMMX": _c("Mexico City: 7,316 ft high density altitude, volcanic ring terrain & complex approaches"),
    "TNCM": _c("St. Maarten Princess Juliana: Low beach approach over Maho & mountain departure turn"),
    "TFFJ": _c("St. Barthelemy: Steep hillside dive over Col de la Tourmente onto 646m beach strip"),
    "TNCS": _c("Saba Juancho E. Yrausquin: 400m cliff-top runway flanked by sheer ocean drops"),

    # Asia / Oceania
    "VQPR": _c("Paro Bhutan: Extreme 7,332 ft Himalayan valley visual slalom with zero ILS guidance"),
    "VNKT": _c("Kathmandu Tribhuvan: Steep Himalayan bowl RNP AR descent & high terrain missed approach"),
    "VNLK": _c("Lukla Tenzing-Hillary: 9,334 ft 11.7% sloped mountain strip with zero go-around option"),
    "ZULS": _c("Lhasa Gonggar: 11,710 ft Tibetan Plateau extreme altitude & steep river valley RNP"),
    "ZUNZ": _c("Nyingchi Mainling: Deep Yarlung Tsangpo Himalayan gorge RNP AR canyon approach"),
    "ZUDC": _c("Daocheng Yading: 14,472 ft world-highest commercial airport with severe performance limits"),
    "NZQN": _c("Queenstown: Alpine Remarkables gorge RNP AR curved approaches & valley windshear"),

    # ==========================================================================
    # CATEGORY B — TECHNICAL / NON-STANDARD APPROACH (+175 PTS ARR / +60 PTS DEP)
    # ==========================================================================
    # France & Corsica
    "LFKJ": _b("Ajaccio Napoleon Bonaparte: Rwy 20 curved mountain valley & bay visual/circling approach", tech_runways=["20"]),
    "LFKB": _b("Bastia Poretta: Steep Corsican ridge lee turbulence & circling Rwy 34", tech_runways=["34"]),
    "LFMN": _b("Nice Cote d'Azur: Rwy 22L/22R Saleya curved visual turn & coastal windshear", tech_runways=["22L", "22R"]),
    "LFML": _b("Marseille Provence: Rwy 31L/31R circling constraints & violent Mistral crosswinds", tech_runways=["31L", "31R"]),
    "LFLS": _b("Grenoble Alpes-Isere: Pre-Alpine valley terrain & dense winter inversion fog"),
    "LFBP": _b("Pau Pyrenees: Pyrenees foothills terrain clearance & Foehn windshear"),
    "LFMP": _b("Perpignan Rivesaltes: Strong Tramontane gusts & Corbieres ridge lee turbulence"),
    "LFMT": _b("Montpellier Mediterranee: Strong Mistral/Tramontane crosswinds & coastal shear"),
    "LFTH": _b("Toulon Hyeres: Steep coastal peninsula hills & tight visual/offset approaches"),
    "LFRB": _b("Brest Bretagne: Rwy 07R non-precision/visual approach & short Rwy 07L/25R (Rwy 25L is standard CAT III ILS)", tech_runways=["07R", "07L", "25R"]),

    # Europe & Mediterranean
    "LICR": _b("Reggio Calabria: Infamous Rwy 33 curved visual approach over Strait of Messina", tech_runways=["33"]),
    "LICJ": _b("Palermo Punta Raisi: Coastal cliff downdrafts & strong Scirocco windshear"),
    "LIRN": _b("Naples Capodichino: Urban terrain, Mount Vesuvius airspace & steep noise constraints"),
    "LIMJ": _b("Genoa Cristoforo Colombo: Seawall runway with Apennine lee rotors & gusts"),
    "LIPB": _b("Bolzano: Narrow South Tyrol alpine valley steep approach & circling terrain"),
    "LGSR": _b("Santorini: Strong summer Meltemi crosswinds & volcanic caldera turbulence"),
    "LGMK": _b("Mykonos: Short 1,903m sloped island strip with fierce Meltemi crosswinds"),
    "LGKR": _b("Corfu Ioannis Kapodistrias: Lagoon causeway runway & Pantokrator mountain shear"),
    "LGIR": _b("Heraklion Nikos Kazantzakis: Offset coastal approach & gusty northern crosswinds"),
    "LGRP": _b("Rhodes Diagoras: Strong Aegean crosswinds & coastal terrain turbulence"),
    "LDDU": _b("Dubrovnik: High coastal karst ridge & notorious severe Bora windshear"),
    "LDSP": _b("Split: Kozjak mountain range Rwy 23 visual circling & Bora gusts", tech_runways=["23"]),
    "LDSB": _b("Brac: High island ridge 1,775 ft plateau strip with strong Bora turbulence"),
    "LDRI": _b("Rijeka Krk: Exposed Adriatic island bridge-zone Bora crosswinds"),
    "LOWS": _b("Salzburg: Steep alpine boundary & Rwy 33 tight visual circling south of German border", tech_runways=["33"]),
    "LOWK": _b("Klagenfurt: Alpine basin terrain clearance & dense winter valley radiation fog"),
    "LSZA": _b("Lugano: Steep 6.65 deg alpine valley approach & short 1,420m lake runway"),
    "LPPR": _b("Porto Francisco Sa Carneiro: Strong Atlantic frontal gusts & coastal low vis"),
    "LPPD": _b("Ponta Delgada Azores: Mid-Atlantic crosswinds, volcanic peaks & fast-changing ceilings"),
    "LPLA": _b("Lajes Terceira: Exposed volcanic island severe Atlantic crosswinds & gusts"),
    "LPCR": _b("Corvo Azores: Ultra-short volcanic island runway with fierce Atlantic turbulence"),
    "GCXO": _b("Tenerife North Los Rodeos: 2,076 ft mountain saddle, low cloud deck & windshear"),
    "GCLA": _b("La Palma: Steep coastal cliffs producing severe crosswind shear on final"),
    "GCGM": _b("La Gomera: Short cliff-top volcanic mesa strip with strong trade-wind rotors"),
    "GCHI": _b("El Hierro: Short 1,250m coastal cliff strip with severe mechanical turbulence"),
    "LEBB": _b("Bilbao: Narrow green valley surrounding runway & strong southerly windshear"),
    "LESO": _b("San Sebastian: Very short 1,754m coastal estuary strip flanked by terrain"),
    "LECO": _b("A Coruna: Short coastal runway with hilly terrain & Atlantic crosswinds"),
    "LEVX": _b("Vigo: High ridge terrain, Atlantic fog & persistent heavy precipitation"),
    "ENTC": _b("Tromso Langnes: Arctic fjord valley terrain, snow contamination & severe gusts"),
    "ENBO": _b("Bodo: Exposed Arctic coastal strip with frequent gale-force crosswinds"),
    "ENEV": _b("Harstad/Narvik Evenes: Northern fjord mountains & severe winter windshear"),
    "ENAT": _b("Alta: Arctic fjord terrain circling & severe winter katabatic windshear"),
    "ENML": _b("Molde Aro: Fjord shoreline strip flanked by steep Romsdal peaks"),
    "ENAL": _b("Alesund Vigra: Exposed North Sea island runway with severe crosswind gusts"),
    "ENVA": _b("Trondheim Vaernes: Valley ridge terrain & winter braking-action crosswinds"),
    "ENBR": _b("Bergen Flesland: Western fjord terrain, heavy rainfall & turbulent gusts"),
    "EGPH": _b("Edinburgh: Forth estuary crosswinds & Pentland Hills lee turbulence"),
    "EGPB": _b("Sumburgh Shetland: Short North Sea peninsula runways with severe gale crosswinds"),
    "EGJJ": _b("Jersey: Short 1,706m Channel Island strip with strong coastal crosswinds & fog"),
    "EGNS": _b("Isle of Man Ronaldsway: Exposed Irish Sea coastal runways & gusty crosswinds"),
    "EICK": _b("Cork: Hilltop airfield prone to strong Atlantic crosswinds & low stratus ceiling"),
    "LLER": _b("Eilat Ramon: Narrow Arava desert valley, high heat & gusty mountain crosswinds"),

    # Americas & Pacific
    "KDCA": _b("Washington Reagan National: Famous Rwy 19 River Visual curving along the Potomac", tech_runways=["19"]),
    "KSAN": _b("San Diego: Steep 3.5 deg Rwy 27 approach over urban hilltop & displaced threshold", tech_runways=["27"]),
    "KSFO": _b("San Francisco: Closely spaced parallel Rwy 28L/28R visual approaches & marine fog"),
    "KPSP": _b("Palm Springs: High San Jacinto mountain wall creating severe desert valley windshear"),
    "KCRW": _b("Charleston Yeager: Hilltop plateau runway with steep drop-offs & EMAS thresholds"),
    "KROA": _b("Roanoke-Blacksburg: Blue Ridge mountain basin with steep offset LDA approach"),
    "KBUR": _b("Burbank Hollywood: Short 5,802 ft urban runways & steep Verdugo mountain terrain"),
    "KTVL": _b("Lake Tahoe: 6,268 ft Sierra Nevada mountain basin & steep departure climb"),
    "KMMH": _b("Mammoth Yosemite: 7,135 ft High Sierra valley with fierce mountain-wave gusts"),
    "KFLG": _b("Flagstaff Pulliam: 7,014 ft high density altitude & San Francisco Peaks terrain"),
    "KABQ": _b("Albuquerque: 5,355 ft high density altitude & Sandia Mountain lee turbulence"),
    "KSLC": _b("Salt Lake City: 4,231 ft Wasatch mountain wall & strong canyon thermal gusts"),
    "PHOG": _b("Kahului Maui: Strong trade-wind funneling through West Maui valley & windshear"),
    "PHLI": _b("Lihue Kauai: Steep volcanic mountain backdrop & gusty Pacific trade crosswinds"),
    "PHTO": _b("Hilo Hawaii: High volcanic slopes & heavy tropical rain showers on approach"),
    "MGGT": _b("Guatemala City La Aurora: 4,952 ft volcanic valley basin & steep terrain final"),
    "MROC": _b("San Jose Juan Santamaria: 3,021 ft volcanic mountain valley & convective shear"),
    "MDSD": _b("Santo Domingo Las Americas: Exposed Caribbean peninsula crosswinds & tropical squalls"),
    "SKBO": _b("Bogota El Dorado: 8,361 ft high-altitude Andean plateau performance constraints"),
    "SCEL": _b("Santiago Arturo Merino Benitez: Steep Andes descent profile & winter valley fog"),
    "SAWH": _b("Ushuaia Malvinas Argentinas: Beagle Channel Fuegian peaks & fierce Patagonian gales"),
    "SCBA": _b("Balmaceda: Steep Patagonian Andes valley & severe southern crosswind gusts"),
    "SCTE": _b("Puerto Montt El Tepual: Heavy southern rain, low ceilings & Andean windshear"),

    # Africa / Indian Ocean / Asia-Pacific
    "FACT": _b("Cape Town: Notorious Table Mountain southeaster rotors & strong runway crosswinds"),
    "FIMP": _b("Mauritius SSR: Coastal mountain ridge lee turbulence & tropical trade-wind gusts"),
    "NZWN": _b("Wellington: Short harbor-to-harbor strip with notorious Cook Strait gale crosswinds"),
    "RJTT": _b("Tokyo Haneda: Offset LDA Rwy 22/23/16 curving approaches & Tokyo Bay windshear", tech_runways=["22", "23", "16L", "16R"]),
    "RJOO": _b("Osaka Itami: Tight Rwy 14L/14R urban mountain circling visual approach", tech_runways=["14L", "14R"]),
    "RJSN": _b("Niigata: Exposed Sea of Japan winter crosswinds, heavy snow & windshear"),
    "RJNT": _b("Toyama: Steep Japanese Alps riverbank runway with tight terrain missed approach"),
    "ROAH": _b("Naha Okinawa: Exposed East China Sea island crosswinds & typhoon-season gusts"),
    "RCTP": _b("Taipei Taoyuan: Frequent strong monsoon crosswinds & severe typhoon windshear"),
    "VHHH": _b("Hong Kong Chek Lap Kok: Lantau Island peak lee turbulence & frequent windshear alerts"),
}


def get_challenging_airport_info(icao: str) -> Optional[Dict[str, object]]:
    """Returns challenging airport metadata dict (with 'icao' and optional 'tech_runways' attached) or None if standard."""
    ic = str(icao or "").strip().upper()
    if not ic:
        return None
    entry = CHALLENGING_AIRPORTS.get(ic)
    if not entry:
        return None
    out: Dict[str, object] = {
        "icao": ic,
        "tier": entry["tier"],
        "label": entry["label"],
        "pts_arr": int(entry["pts_arr"]),
        "pts_dep": int(entry["pts_dep"]),
        "reason": str(entry["reason"]),
    }
    if entry.get("tech_runways"):
        out["tech_runways"] = list(entry["tech_runways"])
    return out


def is_challenging_airport(icao: str) -> bool:
    ic = str(icao or "").strip().upper()
    return bool(ic and ic in CHALLENGING_AIRPORTS)


def get_all_challenging_airports() -> Dict[str, Dict[str, object]]:
    """Returns a JSON-serializable copy of the full challenging airports lookup keyed by ICAO."""
    result: Dict[str, Dict[str, object]] = {}
    for ic, info in CHALLENGING_AIRPORTS.items():
        row: Dict[str, object] = {
            "icao": ic,
            "tier": info["tier"],
            "label": info["label"],
            "pts_arr": int(info["pts_arr"]),
            "pts_dep": int(info["pts_dep"]),
            "reason": str(info["reason"]),
        }
        if info.get("tech_runways"):
            row["tech_runways"] = list(info["tech_runways"])
        result[ic] = row
    return result


def get_contextual_airport_tags(
    icao: str,
    role: str = "ARR",
    elevation_ft: Optional[float] = None,
    max_runway_m: Optional[float] = None,
    active_runway: Optional[str] = None,
) -> List[Dict[str, str]]:
    """
    Returns strictly role-filtered operational briefing tags for an airport:
      - role == 'DEP': ONLY departure tags (TERRAIN SID, SHORT RWY DEP, HIGH ALT DEP, NOISE ABATE).
                       NEVER returns approach/landing tags (CAT B / TECH APP, CAT C BRIEF, STEEP APP, SHORT LDG, HIGH ALT LDG).
      - role == 'ARR': ONLY arrival tags (STEEP APP, CAT C BRIEF / CAT B / TECH APP, SHORT LDG, HIGH ALT LDG).
                       NEVER returns departure tags (TERRAIN SID, SHORT RWY DEP, HIGH ALT DEP, NOISE ABATE).
    """
    ic = str(icao or "").strip().upper()
    norm_role = "DEP" if str(role or "ARR").strip().upper() == "DEP" else "ARR"
    if not ic:
        return []

    elev_val: Optional[float] = None
    if elevation_ft is not None:
        try:
            elev_val = float(elevation_ft)
        except (TypeError, ValueError):
            elev_val = None

    rwy_m: Optional[float] = None
    if max_runway_m is not None:
        try:
            v = float(max_runway_m)
            if v > 0:
                rwy_m = v
        except (TypeError, ValueError):
            rwy_m = None

    is_high_alt = bool((ic in HIGH_ALT_AIRPORTS) or (elev_val is not None and elev_val >= 4000.0))
    is_short_rwy = bool((ic in DEP_SHORT_RWY_AIRPORTS) or (rwy_m is not None and rwy_m < 1850.0))

    tags: List[Dict[str, str]] = []
    if norm_role == "DEP":
        if ic in DEP_TERRAIN_SID_AIRPORTS:
            tags.append({
                "code": "TERRAIN_SID",
                "role": "DEP",
                "label": "TERRAIN SID",
                "tone": "amber",
                "tooltip": "Steep climb gradient & terrain clearance required after liftoff",
            })
        if is_short_rwy:
            tags.append({
                "code": "SHORT_RWY_DEP",
                "role": "DEP",
                "label": "SHORT RWY DEP",
                "tone": "amber",
                "tooltip": "Short takeoff run: strict rotation & thrust management",
            })
        if is_high_alt:
            tags.append({
                "code": "HIGH_ALT_DEP",
                "role": "DEP",
                "label": "HIGH ALT DEP",
                "tone": "amber",
                "tooltip": "High density altitude: reduced climb performance & higher TAS",
            })
        if ic in DEP_NOISE_ABATE_AIRPORTS and len(tags) < 2:
            tags.append({
                "code": "NOISE_ABATE",
                "role": "DEP",
                "label": "NOISE ABATE",
                "tone": "blue",
                "tooltip": "Strict initial climb speed & bank angle discipline",
            })
        return tags[:2]

    # ARRIVAL ROLE ONLY
    chal = CHALLENGING_AIRPORTS.get(ic)
    norm_rwy = normalize_runway_ident(active_runway)
    if ic in ARR_STEEP_APP_AIRPORTS:
        tags.append({
            "code": "STEEP_APP",
            "role": "ARR",
            "label": "STEEP APP",
            "tone": "red",
            "tooltip": str(chal["reason"]) if chal else "Steep glidepath (>= 4.0 deg): strict vertical speed & energy management",
        })
    if chal:
        tech_rwys = [normalize_runway_ident(r) for r in (chal.get("tech_runways") or []) if normalize_runway_ident(r)]
        # Runway-scoped challenging approaches ONLY trigger when the planned (SimBrief) or actual landed runway matches!
        # E.g. LFRB Rwy 25L is a standard CAT III ILS -> NO CAT B / TECH APP tag; Rwy 07R -> active!
        rwy_matches = (not tech_rwys) or (bool(norm_rwy) and norm_rwy in tech_rwys)
        if rwy_matches:
            is_cat_c = str(chal.get("tier") or "").upper() == "CAT_C"
            base_lbl = "CAT C BRIEF" if is_cat_c else "CAT B / TECH APP"
            rwy_lbl = f"{base_lbl} ({norm_rwy})" if (tech_rwys and norm_rwy) else base_lbl
            tags.append({
                "code": "CAT_C_BRIEF" if is_cat_c else "CAT_B_TECH_APP",
                "role": "ARR",
                "label": rwy_lbl,
                "tone": "red" if is_cat_c else "amber",
                "tooltip": str(chal["reason"]),
                "runway": norm_rwy if (tech_rwys and norm_rwy) else "",
            })
    if is_short_rwy and len(tags) < 2:
        tags.append({
            "code": "SHORT_LDG",
            "role": "ARR",
            "label": "SHORT LDG",
            "tone": "amber",
            "tooltip": "Short landing distance available (< 1,850m): strict touchdown zone & braking",
        })
    if is_high_alt and len(tags) < 2:
        tags.append({
            "code": "HIGH_ALT_LDG",
            "role": "ARR",
            "label": "HIGH ALT LDG",
            "tone": "amber",
            "tooltip": "High elevation landing (>= 4,000 ft): higher true groundspeed on touchdown",
        })
    return tags[:2]
