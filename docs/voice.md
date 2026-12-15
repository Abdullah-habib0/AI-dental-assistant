# Browser voice demo

The chat widget offers an optional English call with the fictional Bright Smile Dental receptionist. It explains prices, hours and policies, checks availability and can book, look up, move or cancel appointments. Use fictional information. Transfers and callbacks remain unavailable.

## What runs where

- Next.js checks the request origin and asks FastAPI for a short-lived LiveKit token using the website secret. The browser can publish microphone audio and subscribe to the receptionist in one randomly named room.
- LiveKit dispatches the Python worker named `dental-receptionist`. Silero detects speech and LiveKit's CPU-based `v1-mini` detects turns. LiveKit Inference supplies Deepgram Nova-3 for recognition. The worker sends each spoken reply, including any appointment details read back, directly to Cartesia Sonic 3.6 in one HTTP POST. Playback uses your Cartesia account and credits. [Turn detection](https://docs.livekit.io/agents/logic/turns/turn-detector/) · [Speech recognition](https://docs.livekit.io/agents/models/stt/deepgram/) · [Speech synthesis](https://docs.cartesia.ai/api-reference/tts/bytes)
- The worker sends finalized text to FastAPI. The existing safety classifier runs first. Routine turns use the Groq agent, database facts, clinic document search and the same scheduling service as chat. The default voice safety responses are location-neutral. Set `VOICE_EMERGENCY_REPLY` for approved alternative wording.
- FastAPI stores reservations and active calls in the shared `voice_sessions` table. Any API instance can start a reserved call, respond or hang up. Unclaimed rooms expire after 60 seconds. The defaults allow one active or reserved call, up to 180 seconds, 30 turns and 40 seconds of silence.
- A newer turn or hangup invalidates an unfinished reply. Only replies the worker confirms it played in full enter the next turn's history. The worker disables session recording and text input/output in the room. Speech and text still go to their respective providers.

## Managing appointments by voice

The website sends the login token to FastAPI when reserving a room. Only the user ID
is saved in the encrypted call context. The worker and browser room token receive no
login credentials. Signed-in callers manage their account's appointments. Guests
must say the fictional mobile number used for a guest booking. A matching number
is a demo ownership check and would need stronger verification for real patients.

For example, ask for a check-up on a weekday and choose an available time.
Give a made-up full name and mobile number, including the leading zero. Listen to
the whole summary before saying “Yes, please.” Ask when the appointment is, move it,
then cancel it. Each change needs its own summary and confirmation. Interrupting the
summary, changing the request or ending the call invalidates that approval.

The model can prepare a change. FastAPI performs it only after the worker acknowledges
playback and the next utterance explicitly approves it. The appointment and cached
result commit together. These appointment records persist after the call like chat bookings.

## Shared sessions and cleanup

Use the same Neon `DATABASE_URL` and strong `SECRET_KEY` on every backend instance. Run
`python -m scripts.migrate_voice_sessions` from `backend` before rolling out to an existing
database. It only creates the new table and its expiry index if missing. Startup also
creates missing tables. The local SQLite fallback works for processes sharing one file.

The application stores no audio. It encrypts up to eight recent turns including the
latest response for retries and tool results for the two most recent turns, using a
per-room key derived from `SECRET_KEY`. Rotating
the secret during a call invalidates its context. Voice text stays separate from chat.
Hangup deletes the row. Expired sessions become unusable even if no worker reports
the disconnect. Encrypted rows left by a crash are removed on the next reservation,
backend startup or attempted use of that expired call. Deletion may therefore lag
expiry on an idle deployment. Use fictional information only.

## Prepare a LiveKit project

1. Create a [LiveKit Cloud](https://cloud.livekit.io/) project on the free Build plan. Check project usage, available inference credits, the recognition model and the project's eligibility. Keep billing and paid overages off. The Build allowance is a hard cap shared across the account's free projects. [LiveKit quotas](https://docs.livekit.io/deploy/admin/quotas-and-limits/)
2. Add the project WebSocket URL (`wss://…`), API key and secret to the backend environment as `LIVEKIT_URL`, `LIVEKIT_API_KEY` and `LIVEKIT_API_SECRET`. Use the dashboard's copy control for the actual secret. Selecting masked text can copy a row of dots and cause HTTP 401. Keep the existing `GROQ_API_KEY`, `SECRET_KEY` and `FRONTEND_SECRET`.
3. Generate a separate `VOICE_SERVICE_SECRET` once with `python -c "import secrets; print(secrets.token_urlsafe(48))"` if one is missing. Use the same value on the backend and worker. Keep secrets in the hosting providers' secret settings or ignored environment files.
4. Before making voice available, verify the backend has clinic data and an indexed knowledge base. Configure `DATABASE_URL`, `QDRANT_URL` and `QDRANT_API_KEY` on FastAPI. The default hybrid search sends document passages and search queries to Qdrant Cloud for E5 and BM25. Use a public HTTPS API origin for the hosted worker. A local API address only works for a local worker.
5. In the `voice_worker` directory, use the LiveKit CLI with the correct project. The worker image uses Python 3.14. Configure `VOICE_API_URL` with the HTTPS origin, without `/api/v1`, `VOICE_SERVICE_SECRET` and `CARTESIA_API_KEY` as worker secrets. Keep the Cartesia key in the worker only. Update it in both LiveKit Cloud and the local worker environment when rotating it. LiveKit Cloud supplies the LiveKit credentials. The initial `lk agent create` registers and deploys the worker and generates the project-specific `livekit.toml`. Keep local environment files and virtual environments out of the build. [Deployment guide](https://docs.livekit.io/deploy/agents/quickstart/) · [Secrets](https://docs.livekit.io/deploy/agents/secrets/)
6. Set `VOICE_ENABLED=true` on FastAPI and restart it. Set `NEXT_PUBLIC_VOICE_ENABLED=true` before building Next.js, then rebuild or restart its development server. The website also needs `API_URL` and its matching `FRONTEND_SECRET`. Leave both flags false for text-only use.

## Voice samples

From `voice_worker`, run `.venv\Scripts\python.exe speech_http.py patient "Could I book a check-up?" patient.wav` on Windows. Choose `receptionist` for Archie or `patient` for Colin. Each run generates one 44.1 kHz PCM WAV. Live calls use the caller?s microphone and the receptionist voice. Set `VOICE_TTS_VOICE` to override the receptionist in live calls.

## Test

For a local integration check, use the same project credentials in the worker's local `.env` as in the backend. The worker's `VOICE_API_URL` can be `http://127.0.0.1:8000` during development. Use separate terminals from the repository root.

```powershell
Set-Location backend
.\venv\Scripts\python.exe -m uvicorn app.main:app --port 8000 --loop asyncio:SelectorEventLoop
```

```powershell
Set-Location voice_worker
# Create the environment once on a fresh checkout
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m livekit.agents download-files
.\.venv\Scripts\python.exe -m livekit.agents start main.py --dev
```

```powershell
Set-Location ..\AI-dental-assistant-frontend
# Install dependencies once on a fresh checkout
npm.cmd ci
npm.cmd run dev
```

Use HTTPS or localhost. Open **Chat with us → Voice → Start a voice call**. Allow microphone access. Check the greeting, ask about cancellation notice, interrupt a reply, mute and unmute, then end the call. Confirm the microphone indicator clears, a second call starts with fresh history and the project dashboard shows usage. Repeat with the development PC off after deployment.

For offline checks, run `python -m pytest -q` in the backend environment, `python -m unittest` in the worker environment, and `npm.cmd run lint` and `npm.cmd run build` in the frontend. Live audio, provider latency and telephone eligibility require separate live checks.

## Later stages

Browser rooms require a reservation from the backend. Incoming telephone rooms need their own admission path and SIP dispatch configuration after the browser call is verified. Patient verification, appointment confirmations, callback records, a staff dashboard, reminders and real outbound calls are outside this first release.
