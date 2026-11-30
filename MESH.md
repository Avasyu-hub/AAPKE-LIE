# Automatic phone-to-phone relay (Android app)

With no network, a claim travels **by itself** from phone to phone (Bluetooth + Wi-Fi, no internet)
until any phone with the app gets internet and delivers it. The server's signed receipt then travels
back the same way, every carrying phone deletes its copy, and the victim gets
"Your claim reached the relief office".

## What travels
One sealed package per claim (`frontend/src/utils/mesh.js` → `sealClaimPackage`, version 2):
- form fields, typed text and/or voice note (the server runs the same AI extraction)
- every photo, compressed to 1600 px, with its **GPS, accuracy and time**
- the family's **vault / DigiLocker documents** saved on the phone
- a private tracking token (only the victim's phone has it)

The package is encrypted for the relief server only (RSA-4096 + AES-256-GCM) and **signed by the
phone that sealed it** (ECDSA P-256). Relay phones cannot read it, but they check the signature and
refuse damaged or altered copies. The server ties a claim ID to the first phone key, so nobody can
replace someone else's claim. Receipts are signed by the server; a forged receipt never deletes anything.

## How the relay behaves (`frontend/android/meshcore`, plain Java, tested)
- Two phones meet → swap lists → each asks for what it is missing → receipts are passed on.
- Own claims first, then urgent (elderly, disabled, ...), then closest to expiring.
- Limits (from `backend/rules/mesh_policy.json` via `/mesh/public-key`): 8 MB per claim,
  120 MB and 40 claims per phone, 7-day lifetime, 10 claims per hour from any one phone.
- Battery below 25 % (and not charging) or battery saver on → stops carrying others' claims,
  still sends its own.
- Scans for nearby phones in short bursts (45 s on / 60 s off) to save battery.
- Carried packages survive restarts; the relay switches back on after a reboot.
- From late 2026 Android no longer turns radios on for apps: the app asks the user to switch on
  Bluetooth / Wi-Fi.

## Get the app
1. Push to GitHub. The **Android app** workflow builds it (about 10 minutes).
2. GitHub → **Actions** → **Android app** → latest run → **Artifacts** → `aapke-liye-apk` (zip with `app-debug.apk`).
3. Copy it to the phone, open it, allow "install unknown apps".

The app talks to `https://aapke-liye.onrender.com`. To use another server, set a repository
variable `APP_SERVER_URL` (Settings → Secrets and variables → Actions → Variables).

## Demo with two phones
1. Open the app **once with internet** on both phones (it saves the relief office key).
2. On both: **Mesh** page → **Turn on relay** → allow "Nearby devices" → Bluetooth (and Wi-Fi) on.
3. Phone A: airplane mode, then turn Bluetooth and Wi-Fi back on (still no internet).
   File a claim with photos and submit: it is sealed and handed to the relay.
4. Phone B: also offline. Bring the phones close: within about a minute B shows "carrying 1 claim".
5. Phone B: turn mobile data on. It delivers the claim; the officer dashboard shows it.
6. Bring A and B close again: A gets "Your claim reached the relief office".

## Tests
- Relay core (simulated phones): `cd frontend/android && ./gradlew :meshcore:meshSimulation`
  (also runs in the GitHub workflow). Without Gradle:
  `javac -d /tmp/mc $(find meshcore/src -name "*.java") && java -cp /tmp/mc in.aapkeliye.mesh.core.MeshSimulation`

## Not yet
- iPhone: the relay core is plain Java and the package format is shared; an iOS version needs a Mac
  and the Nearby Connections iOS library.
- The web version (browser) cannot relay automatically; it keeps the manual QR / file hand-off.
