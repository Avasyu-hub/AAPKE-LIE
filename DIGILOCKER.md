# DigiLocker: consent once, documents fetched when the claim arrives

1. **Once, with internet** (Prepare page → *Connect DigiLocker*): the family picks which documents to
   share (Aadhaar, ration card, land record, ...) and approves on **DigiLocker's own page**. The app
   never sees their login or OTP. DigiLocker gives **our server** a permission key, stored encrypted
   on the server only (never on phones or in mesh packages).
2. **Claim filed** (online, or offline through the phone-to-phone relay): the claim only says
   *"fetch these documents for this family"*. When it reaches the server, the server fetches them
   straight from DigiLocker and attaches them. The officer sees one of: fetched, partly fetched,
   pending (never connected), permission expired, DigiLocker unreachable.
3. **Officer needs one more document**: *Ask for a document* on the claim. If the family already
   allowed it, it is fetched at once. Otherwise the family sees *"The relief office needs: …"* on the
   Track page and taps *Allow on DigiLocker* for just that document.

Safeguards (all tested):
- only documents the family allowed can be fetched; permission ends after `DIGILOCKER_CONSENT_DAYS`
  (365) or as soon as they tap *Disconnect DigiLocker*
- fetched copies are stored **encrypted** and opened only by the claimant (claim token) or an officer
  (staff key); every opening is in the audit log
- copies are **deleted when the claim is Disbursed or Rejected** (originals stay in DigiLocker)
- a mesh package can only name a family's DigiLocker if it carries that family's vault token
- the login flow uses OAuth 2.0 + PKCE, one-time responses, and never redirects to other websites

## Sandbox now, real DigiLocker later
With no DigiLocker keys, the server runs a **built-in sandbox simulator** at `/digilocker-sim` that
speaks the same API (authorize, token, issued documents, file) and returns sample documents marked
SANDBOX. When you get partner keys from API Setu, set in the server settings:
```
DIGILOCKER_CLIENT_ID=...
DIGILOCKER_CLIENT_SECRET=...
DIGILOCKER_REDIRECT_URI=https://YOUR-SERVER/digilocker/callback   # the one you registered
PUBLIC_BASE_URL=https://YOUR-SERVER
```
No code changes. DigiLocker requires the server to be in India (Cloud Run `asia-south1` qualifies).
If DigiLocker gives you different API paths, they are settings too (`DIGILOCKER_*_PATH`).

## Not yet
- In the Android app, DigiLocker's page opens inside the app and returns to the web version of the
  Prepare page; a deep link back into the app can be added later.
- SMS for officer requests: requests appear in the app (Track page); there is no SMS gateway yet.
