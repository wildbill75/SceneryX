# SCENERYX PRIVACY POLICY

**Last Updated: December 2026**  
**Publisher:** Sidestick Priority  
**Software:** SceneryX (Desktop Application for Microsoft Windows)

SceneryX is built **local-first**: your scenery library, logbook, settings and benchmarks stay on your computer. Two optional features send data over the Internet, the **global leaderboard** and **automatic crash reports**. Both are **off by default** and are only turned on if you tick them, on the privacy screen shown at first launch or later in **Settings > Privacy**. You can turn them off again at any time.

This policy explains what stays on your computer, what is sent and when, and how to delete it.

---

### 1. DATA THAT STAYS ON YOUR COMPUTER

1.1. SceneryX stores its data in `%APPDATA%\SceneryX\` on your computer, including:
- `settings.json`: your preferences (language, currency, paths, privacy choices).
- `installed_airports.json`, `library_snapshot.json`: the index of sceneries found in your MSFS folders.
- `ratings.json`, `custom_prices.json`: your own ratings and price overrides.
- `logbook.db`: your logbook (flights, rotations, landing grades, career points, badges).
- `leaderboard_profile.json`: your callsign and a random pilot ID (used only if you share on the leaderboard).
- `crash_reports\`: local error reports, kept on your computer.
- `custom_profiles\`, benchmark reports and caches.
- `moved_aside.jsonl`: the list of scenery folders SceneryX kept aside instead of overwriting them.

1.2. These files are not synchronized to any cloud service. Only the optional features in section 2 send a part of this data, and only with your consent.

---

### 2. OPTIONAL DATA SENT ONLY WITH YOUR CONSENT

2.1. **Global leaderboard (off by default)**
- **What is sent:** a random pilot ID generated on your computer (not linked to your name, e-mail or hardware), the callsign you choose, your career points, number of flights and completed rotations, average landing grade, smoothest touchdown rate, strongest crosswind landing, and the score and route of your best rotation.
- **When:** after each flight (arrival at the gate), when you change your callsign, or when you press SYNC.
- **Where:** a database hosted by Supabase (supabase.co), operated for SceneryX.
- **Purpose:** to show the community standings in the Pilot Hub.
- **How long:** until you delete it.
- **Delete it:** **Settings > Privacy > Delete My Leaderboard Data** removes your row from the leaderboard and turns sharing off. Your local logbook is not affected.

2.2. **Automatic crash reports (off by default)**
- **What is sent:** the error message and technical trace, the recent application log and actions, an anonymous machine ID (a one-way hash, it cannot be turned back into your Windows identifiers) and your hardware specifications (GPU, driver, memory). User names inside file paths are replaced by `USER`.
- **When:** only when an unexpected error occurs in SceneryX.
- **Where:** by e-mail to SceneryX support (contact@sidestickpriority.com).
- **Purpose:** to find and fix bugs.

2.3. **Manual bug reports:** when you use **Report an Issue**, SceneryX prepares a diagnostic package that you review before sending it yourself.

2.4. **Viewing the leaderboard** downloads the public standings without sending your own statistics.

---

### 3. OTHER INTERNET CONNECTIONS

Some features need to download information. These requests do not contain your personal data, but like any Internet request they reveal your IP address to the service contacted:

- **SimBrief (Navigraph):** your public SimBrief Pilot ID or user name is used to fetch your flight plan. SceneryX never asks for your password.
- **Weather and traffic:** aviationweather.gov and open-meteo.com (weather), VATSIM (online traffic).
- **Scenery price comparison:** the search pages of scenery stores (for example simMarket, Orbx, Aerosoft) when you open a price comparison.
- **Images and fonts:** airline logos and country flags shown by the interface (fonts and icons are bundled with the app).
- **Updates:** GitHub (raw.githubusercontent.com) to check for and download SceneryX updates.
- **Hardware advice:** TechPowerUp, to check the latest NVIDIA driver version.

---

### 4. LICENSE AND PAYMENT

Your license key is checked by the SceneryX installer with Gumroad over HTTPS. Payment is handled by Gumroad as Merchant of Record: SceneryX never receives your card or billing details.

---

### 5. YOUR RIGHTS

5.1. **Withdraw consent:** untick the leaderboard or crash report options in **Settings > Privacy** at any time.

5.2. **Erase leaderboard data:** use **Delete My Leaderboard Data**. If it cannot be completed (for example offline), contact us with your callsign and we will remove it.

5.3. **Erase local data:** "Reset Database" and "Reset Pilot Logbook" in Settings, or delete the folder `%APPDATA%\SceneryX\`.

5.4. **Access, correction, questions:** contact us at the address below.

---

### 6. CONTACT

**Sidestick Priority**  
E-mail: contact@sidestickpriority.com  
Project repository: `https://github.com/wildbill75/SceneryX`
