# Codex Implementation Plan — AI Dental Voice Calling Agent

## 1. Project overview

**Repository:** https://github.com/Abdullah-habib0/AI-dental-assistant

Extend the existing AI Dental Assistant with a real-time voice calling agent that can communicate naturally with patients, answer questions, understand their concerns and provide appointment-related assistance.

The existing chatbot and website must continue functioning normally.

### Project constraints

- Zero monthly subscription cost.
- Use renewable free-tier allowances wherever possible.
- Everything must be cloud-hosted.
- No dependency on the developer's personal computer.
- Developer is based in Pakistan.
- English-speaking voice assistant.
- Real US telephone number through LiveKit Cloud, subject to account eligibility.
- Reuse existing AI agent intelligence and business logic.
- No paid services without explicit approval.
- Use fictional patient information during development.

---

# 2. Final technology stack

| Component | Technology |
|---|---|
| Voice orchestration | LiveKit Agents |
| Voice agent hosting | LiveKit Cloud |
| Telephone number | LiveKit US local number |
| Browser communication | WebRTC |
| Voice activity detection | LiveKit Silero VAD plugin |
| Contextual turn detection | LiveKit Turn Detector |
| Speech-to-text | Groq Whisper or LiveKit Inference |
| Primary text-to-speech | Cartesia |
| Secondary text-to-speech | ElevenLabs |
| Main LLM | Existing Groq GPT-OSS-120B |
| Safety classifier | Existing Groq GPT-OSS-20B |
| Agent orchestration | Existing LangGraph |
| Backend | Existing FastAPI |
| Frontend | Existing Next.js |
| Knowledge retrieval | Existing Qdrant RAG |
| Development database | SQLite |
| Cloud database | Neon or Supabase PostgreSQL |
| Deployment | Docker and cloud hosting |

Verify the current free-tier allowances, API availability, commercial usage restrictions and provider compatibility before finalizing dependencies.

## LiveKit Cloud free allowances

Based on the pricing researched earlier:

| Resource | Monthly allowance |
|---|---:|
| US local telephone number | 1 |
| Incoming telephone minutes | 50 |
| Agent hosting minutes | 1,000 |
| Third-party SIP minutes | 1,000 |
| AI inference credits | $2.50 |
| Silero VAD | Included within agent compute |
| Monthly subscription | $0 |

The allowances are separate. Verify them against the actual LiveKit account before deployment.

Real outbound telephone calls require an external SIP carrier. Exclude paid outbound calling from the initial release.

---

# 3. Features to implement

## Phase 1 — Core voice assistant

- Real-time two-way voice conversations.
- Natural English-speaking AI receptionist.
- Speech recognition.
- Natural speech generation.
- Voice activity detection.
- Contextual turn detection.
- Interruption handling.
- Conversation memory.
- Integration with the existing LangGraph agent.
- Knowledge retrieval from clinic documents.
- Existing emergency detection.
- Browser-based voice calling.

## Phase 2 — Telephone integration

- Provision a free LiveKit US number if eligible.
- Receive incoming telephone calls.
- Automatically answer incoming calls.
- Introduce the AI receptionist.
- Handle patient enquiries.
- Detect silence and disconnected calls.
- End conversations politely.
- Generate structured call outcomes.

## Phase 3 — Patient concern handling

- Ask patients about their concerns.
- Understand treatment-related confusion.
- Handle dental anxiety.
- Answer pricing questions.
- Answer appointment preparation questions.
- Identify requests for human assistance.
- Detect potentially urgent situations.
- Record callback requests.
- Provide clinic-approved information.

## Phase 4 — Appointment management

- Check available appointment slots.
- Book appointments.
- Retrieve verified patient appointments.
- Reschedule appointments.
- Cancel appointments.
- Confirm appointment attendance.
- Implement voice-specific confirmation safeguards.

## Phase 5 — Outbound reminders

- Automatically identify upcoming appointments.
- Schedule reminders.
- Simulate outgoing calls through browser sessions.
- Ask about attendance and concerns.
- Record patient responses.
- Support future SIP carrier integration.

Keep real outbound telephone calling disabled until a suitable carrier is available and authorized.

---

# 4. Existing repository analysis

Before implementing anything, Codex must inspect the existing repository, README and applicable `AGENTS.md` instructions.

Pay particular attention to these files:

```text
backend/app/agent/graph.py
backend/app/agent/llm.py
backend/app/agent/tools.py
backend/app/agent/safety.py
backend/app/agent/prompts.py

backend/app/features/chat/service.py
backend/app/features/chat/routes.py
backend/app/features/scheduling/service.py
backend/app/features/knowledge/service.py

backend/app/core/config.py
backend/app/core/rate_limiting.py

backend/app/api/v1/router.py
backend/app/main.py

frontend/src/components/chat/chat-widget.tsx
frontend/src/components/chat/chat-context.tsx
frontend/src/lib/backend.ts
frontend/src/lib/chat-proxy.ts
```

### Existing functionality to reuse

The repository already contains:

- LangGraph agent execution.
- Safety classification.
- Emergency responses.
- Database-backed clinic information.
- RAG knowledge retrieval.
- Appointment scheduling.
- Appointment ownership validation.
- Double-booking prevention.
- Two-step appointment confirmation.
- Conversation management.
- Authentication.
- Rate limiting.

Avoid duplicating this functionality.

The main integration point is the existing function:

```python
async def run_turn(
    graph,
    history: list[BaseMessage],
    message: str,
    user: User | None
) -> TurnResult:
```

The voice assistant should pass finalized patient speech transcriptions into this agent and convert appropriate responses back into speech.

---

# 5. System architecture

```text
             PATIENT
                │
       ┌────────┴────────┐
       │                 │
  Telephone Call    Website Call
       │                 │
       │               WebRTC
       │                 │
       └────────┬────────┘
                │
          LiveKit Cloud
                │
       Python Voice Worker
                │
           Silero VAD
                │
      LiveKit Turn Detector
                │
         Speech-to-Text
                │
         FastAPI Backend
                │
        Safety Classifier
                │
       ┌────────┴─────────┐
       │                  │
    Routine          Emergency
       │                  │
 LangGraph Agent    Fixed Response
       │                  │
 ┌─────┼──────────┐       │
 │     │          │       │
 RAG   Database   Tools   │
 │     │          │       │
 └─────┴─────┬────┘       │
             │            │
             └──────┬─────┘
                    │
           Voice Response
                    │
             Text-to-Speech
                    │
              LiveKit Cloud
                    │
                 Patient
```

The LiveKit worker handles audio communication.

The FastAPI backend remains responsible for application intelligence, authorization, safety and database operations.

---

# 6. Proposed folder structure

Extend the existing repository as follows:

```text
AI-dental-assistant/
│
├── backend/
│   ├── app/
│   │   ├── agent/
│   │   │   ├── graph.py
│   │   │   ├── llm.py
│   │   │   ├── tools.py
│   │   │   ├── prompts.py
│   │   │   ├── safety.py
│   │   │   ├── voice_prompts.py
│   │   │   └── voice_tools.py
│   │   │
│   │   ├── features/
│   │   │   ├── voice/
│   │   │   │   ├── __init__.py
│   │   │   │   ├── routes.py
│   │   │   │   ├── schemas.py
│   │   │   │   ├── service.py
│   │   │   │   ├── models.py
│   │   │   │   ├── session.py
│   │   │   │   └── confirmation.py
│   │   │   │
│   │   │   ├── concerns/
│   │   │   │   ├── models.py
│   │   │   │   ├── service.py
│   │   │   │   └── routes.py
│   │   │   │
│   │   │   └── reminders/
│   │   │       ├── models.py
│   │   │       ├── scheduler.py
│   │   │       └── service.py
│   │   │
│   │   └── core/
│   │       └── config.py
│   │
│   └── tests/
│       ├── test_voice.py
│       ├── test_voice_safety.py
│       ├── test_voice_confirmation.py
│       └── test_reminders.py
│
├── voice_worker/
│   ├── main.py
│   ├── agent.py
│   ├── config.py
│   ├── providers.py
│   ├── backend_client.py
│   ├── requirements.txt
│   ├── Dockerfile
│   ├── livekit.toml
│   ├── .env.example
│   └── tests/
│
├── frontend/
│   └── src/
│       ├── components/
│       │   └── voice/
│       │       ├── voice-call.tsx
│       │       ├── voice-controls.tsx
│       │       └── voice-visualizer.tsx
│       │
│       └── app/
│           └── api/
│               └── voice/
│                   └── token/
│                       └── route.ts
│
└── docs/
    └── voice.md
```

Only create files when their functionality is being implemented.

---

# 7. Environment configuration

## Backend `.env`

Preserve the existing configuration variables and introduce the following:

```env
SECRET_KEY=
GROQ_API_KEY=
FRONTEND_SECRET=

VOICE_ENABLED=false
VOICE_SERVICE_SECRET=

LIVEKIT_URL=
LIVEKIT_API_KEY=
LIVEKIT_API_SECRET=

VOICE_MAX_DURATION_SECONDS=180
VOICE_MAX_CONCURRENT_CALLS=1
```

## Frontend `.env.local`

```env
API_URL=http://127.0.0.1:8000
FRONTEND_SECRET=

NEXT_PUBLIC_VOICE_ENABLED=false
```

## Voice worker `.env`

```env
LIVEKIT_URL=
LIVEKIT_API_KEY=
LIVEKIT_API_SECRET=

VOICE_API_URL=
VOICE_SERVICE_SECRET=

GROQ_API_KEY=
CARTESIA_API_KEY=
ELEVEN_API_KEY=

STT_PROVIDER=groq
TTS_PROVIDER=cartesia

VOICE_LANGUAGE=en
VOICE_MAX_DURATION_SECONDS=180
```

These are proposed configuration names. Keep only the credentials required by the selected providers in each service.

### Configuration rules

- Never hardcode credentials.
- Never commit `.env` files.
- Create sanitized `.env.example` files.
- Keep API secrets server-side.
- Use separate secrets for worker-to-backend authentication.
- Maintain existing chatbot functionality when voice credentials are missing.
- Keep voice disabled by default.
- Rotate any previously exposed credentials before live testing.

---

# 8. LiveKit voice worker implementation

Create an independent Python voice worker deployed on LiveKit Cloud.

The worker must handle:

- Room connections.
- Participant connections.
- Microphone audio.
- Speech detection.
- Transcription.
- Conversation turns.
- Audio playback.
- Interruptions.
- Call disconnection.
- Resource cleanup.

### Required packages

Evaluate current compatible versions of:

```text
livekit-agents
livekit-api
livekit-plugins-silero
livekit-plugins-groq
livekit-plugins-cartesia
livekit-plugins-elevenlabs
httpx
pydantic-settings
```

Use LiveKit Inference directly where it provides a suitable free-tier integration.

Pin dependency versions after compatibility testing.

### VAD and turn detection

Use:

- LiveKit's Silero VAD plugin.
- LiveKit's contextual turn detector.
- The current SDK's supported turn detection interface.

For SDK versions supporting it, the configuration may resemble:

```python
from livekit.agents import AgentSession, inference
from livekit.plugins import silero

session = AgentSession(
    vad=silero.VAD.load(),
    turn_handling={
        "turn_detection": inference.TurnDetector(
            version="v1-mini"
        )
    }
)
```

Validate against the installed SDK.

Both components should run inside the hosted voice worker. No personal computer, separate VAD API subscription or dedicated VAD server should be required.

### Speech pipeline

```text
Incoming audio
      ↓
Speech detection
      ↓
Incremental transcription
      ↓
End-of-turn detection
      ↓
Finalized patient message
      ↓
Existing LangGraph agent
      ↓
Validated response
      ↓
Speech synthesis
      ↓
Audio playback
```

Do not invoke the complete LangGraph agent for every partial transcript.

---

# 9. Voice-specific agent integration

Create a separate voice configuration for the existing LangGraph agent.

The initial voice agent must have restricted tool access.

## Initial allowed tools

```python
VOICE_TOOLS = [
    search_clinic_documents,
]
```

Public clinic facts, including verified prices, should remain available through existing database services.

## Tools to enable after verification is implemented

```python
VOICE_TOOLS = [
    search_clinic_documents,
    find_available_times,
    find_my_appointments,
    prepare_booking,
    prepare_cancellation,
    prepare_reschedule,
    confirm_action,
    request_human_callback,
    record_patient_concern,
    confirm_attendance,
]
```

Implement real server-side authorization for each sensitive tool.

Never allow the model to determine whether a caller is authenticated.

---

# 10. Voice-specific system prompt

Create an optimized system prompt for telephone conversations.

```text
You are the AI receptionist for Bright Smile Dental.

You communicate through spoken English.

Speak naturally, politely and professionally.

Introduce yourself as an AI receptionist at the
beginning of the call.

Keep responses concise and conversational.

Use short sentences.

Ask one question at a time.

Avoid markdown, bullet points, technical formatting
and unnecessarily long explanations.

When a patient describes a concern, acknowledge it
and ask a relevant clarification question.

Use clinic-approved information for questions about
services, treatments, preparation and policies.

Only provide prices and availability returned by
the clinic's trusted systems.

Never invent clinic details.

Never diagnose dental or medical conditions.

Never prescribe medication or recommend dosages.

Never guarantee treatment outcomes.

Offer human assistance when the patient's concern
requires clinical judgment.

Never disclose patient information before successful
identity verification.

Never make appointment changes without explicit,
validated confirmation.

If the caller interrupts, stop speaking and listen.

If the caller requests to end the conversation,
close the call politely.

Never claim that an action has been completed unless
the backend confirms its completion.

During demonstration mode, clearly explain that
this is a fictional clinic and no real clinical
assistance or callback will be provided.
```

The existing safety architecture must take precedence over these conversational instructions.

---

# 11. FastAPI endpoints

Register voice routes under the existing `/api/v1` router.

| Method | Endpoint | Purpose |
|---|---|---|
| POST | `/api/v1/voice/token` | Generate browser room token |
| POST | `/api/v1/voice/turn` | Process finalized speech |
| POST | `/api/v1/voice/end` | Terminate session and clean up |
| POST | `/api/v1/voice/verify` | Verify patient identity |
| POST | `/api/v1/voice/concern` | Record concern |
| POST | `/api/v1/voice/callback` | Request human assistance |
| GET | `/api/v1/voice/calls` | Authorized staff call history |
| GET | `/api/v1/voice/calls/{id}` | Retrieve call details |
| POST | `/api/v1/reminders/test` | Simulate reminder call |

Implement endpoints incrementally.

### Voice turn example request

```json
{
  "call_id": "call_123",
  "turn_id": "turn_004",
  "text": "I am worried about my appointment tomorrow."
}
```

### Example response

```json
{
  "call_id": "call_123",
  "turn_id": "turn_004",
  "reply": "I understand. Is there something specific about the appointment that worries you?",
  "urgency": "routine",
  "requires_human": false,
  "end_call": false
}
```

### Security requirements

- Authenticate worker requests.
- Issue short-lived LiveKit tokens.
- Generate unpredictable room identifiers.
- Create isolated rooms for every caller.
- Apply rate limits.
- Prevent duplicate turn processing.
- Reject unauthorized requests.
- Never expose LiveKit API secrets to the browser.
- Bound conversation memory.
- Clean up abandoned conversations.

---

# 12. Frontend voice interface

Add voice calling functionality to the existing chatbot interface.

Preserve the website's current design system, colors, typography and responsive behavior.

### Initial state

```text
┌───────────────────────────────────┐
│  Bright Smile Dental              │
│  AI Assistant                     │
├───────────────────────────────────┤
│                                   │
│   How would you like to talk?     │
│                                   │
│   [ 💬 Chat ]   [ 🎙 Voice ]     │
│                                   │
│       Start a voice call          │
│                                   │
└───────────────────────────────────┘
```

### Active call state

```text
┌───────────────────────────────────┐
│  Bright Smile Dental              │
│  ● Connected              01:24   │
├───────────────────────────────────┤
│                                   │
│           ▂▃▅▇▅▃▂                 │
│                                   │
│         AI is listening           │
│                                   │
│    [ Mute ]        [ End Call ]   │
│                                   │
└───────────────────────────────────┘
```

### Required states

- Idle.
- Requesting microphone permission.
- Connecting.
- Connected.
- Listening.
- Thinking.
- Speaking.
- Muted.
- Reconnecting.
- Disconnected.
- Error.
- Free quota exhausted.

### UI requirements

- Mobile responsive.
- Accessible buttons.
- Keyboard support.
- Real audio-driven waveform.
- Call duration display.
- Microphone mute and unmute.
- End-call button.
- Graceful microphone permission errors.
- Automatic microphone cleanup.
- Option to return to text chat.
- AI and fictional clinic disclosure.

Use `livekit-client` for browser communication.

---

# 13. Patient distress and concern handling

This is one of the main objectives of the project.

The agent should listen to patient concerns and respond appropriately.

| Patient statement | Expected behavior |
|---|---|
| I'm scared of my treatment. | Acknowledge anxiety and ask what concerns them |
| I don't understand the procedure. | Retrieve approved clinic information |
| I'm confused about the price. | Retrieve verified pricing |
| I forgot my appointment time. | Verify identity before retrieval |
| I have severe tooth pain. | Apply existing safety classification |
| I'm having difficulty breathing. | Immediately provide emergency guidance |
| I'm unhappy with my treatment. | Register a complaint and offer human assistance |
| I want to speak to a person. | Transfer or request a callback when available |

### Structured concern classification

```python
class PatientConcern(BaseModel):
    category: Literal[
        "anxiety",
        "pricing",
        "appointment",
        "procedure",
        "preparation",
        "clinical",
        "complaint",
        "other"
    ]

    summary: str

    urgency: Literal[
        "routine",
        "urgent",
        "emergency"
    ]

    requires_human: bool
    callback_requested: bool
```

The concern classifier must never downgrade an existing emergency classification.

Avoid inferring medical conditions from tone of voice alone.

---

# 14. Emergency handling

Preserve the existing safety-first architecture.

Every finalized patient message must pass through the safety classifier before normal agent execution.

```text
Patient message
       │
Safety classifier
       │
       ├── Routine → Normal agent
       │
       ├── Urgent → Approved urgent response
       │
       ├── Emergency → Fixed emergency response
       │
       └── Failure → Safe fallback
```

The existing repository contains UK-specific emergency instructions.

Because callers may be located in different countries, implement configurable voice emergency responses.

For unknown caller locations, use wording such as:

> This could be a medical emergency. Please call your local emergency services immediately.

Never assume a caller is physically located in the US because they dialled a US number.

---

# 15. Interruption handling

The voice agent must support natural interruptions, also known as barge-in.

Example:

> **AI:** Your next available appointment is on Tuesday at—
>
> **Patient:** Sorry, I can't do Tuesday.

The system must:

1. Stop current audio playback immediately.
2. Invalidate any pending response generation.
3. Capture the patient's new speech.
4. Prevent stale responses from playing.
5. Update conversation context appropriately.
6. Invalidate incomplete appointment confirmations.
7. Generate a relevant new response.

Use LiveKit's interruption management capabilities.

Maintain playback state so that the system knows whether important information was actually spoken.

---

# 16. Voice appointment confirmation

The existing repository already implements:

```text
prepare_booking()
prepare_cancellation()
prepare_reschedule()
confirm_action()
```

Extend these safeguards for telephone conversations.

A voice confirmation must satisfy all of the following:

- Patient identity has been verified.
- The action belongs to the current call.
- The action remains valid.
- The complete summary has been played.
- The summary was not interrupted.
- The patient explicitly confirmed the action.
- No relevant details have changed.
- The action has not already been executed.

Example structure:

```python
class VoiceConfirmation(BaseModel):
    action_id: str
    call_id: str
    identity_verified: bool
    summary_played: bool
    interrupted: bool
    explicit_confirmation: bool
    consumed: bool
```

Ambiguous responses must trigger clarification.

Preserve the existing database-level protection against double bookings.

---

# 17. Database additions

Introduce database tables incrementally as their corresponding features become available.

### `voice_calls`

```text
id
patient_id
appointment_id
direction
provider_call_id
status
started_at
ended_at
duration_seconds
urgency
outcome
identity_verified
```

### `patient_concerns`

```text
id
call_id
patient_id
category
summary
urgency
requires_human
status
created_at
resolved_at
```

### `callback_requests`

```text
id
call_id
patient_id
reason
priority
status
assigned_to
created_at
completed_at
```

### `reminder_jobs`

```text
id
appointment_id
appointment_version
scheduled_at
status
attempt_count
last_attempt_at
next_attempt_at
```

### `communication_preferences`

```text
id
patient_id
voice_reminders_enabled
preferred_language
preferred_call_time
permission_recorded_at
opted_out_at
```

Disable raw audio recording and complete transcript persistence by default.

Use database migrations for persistent production deployments.

---

# 18. Free-tier management

Implement provider abstraction so that speech services can be changed without rewriting the agent.

```text
Text-to-Speech Interface
         │
         ├── Cartesia
         ├── ElevenLabs
         └── LiveKit Inference
```

```text
Speech-to-Text Interface
         │
         ├── Groq Whisper
         └── LiveKit Inference
```

### Rules

- Track provider usage.
- Handle quota exhaustion.
- Respect provider-specific reset dates.
- Implement configurable provider selection.
- Allow fallback only to authorized providers.
- Never automatically enable paid services.
- Limit initial call duration to three minutes.
- Initially allow one concurrent conversation.
- Configure provider-side spending limits where available.
- Disable expensive functionality when free allowances are exhausted.
- Keep the text chatbot operational whenever possible.

A free speech generation allowance does not automatically include telephone carrier charges.

---

# 19. Cloud deployment

The developer cannot host the application on their personal computer.

All production-facing services must run remotely.

| Service | Deployment target |
|---|---|
| Frontend | Vercel or another suitable free host |
| FastAPI backend | Free cloud compute with sufficient memory |
| Voice worker | LiveKit Cloud |
| VAD | Inside LiveKit worker |
| Turn detection | Inside LiveKit worker |
| Database | Neon or Supabase |
| Vector database | Qdrant Cloud |
| LLM | Groq API |
| Speech generation | Cartesia / ElevenLabs |
| Telephone infrastructure | LiveKit Cloud |

The existing backend loads an embedding model that consumes approximately 570 MB of memory according to the repository README.

Evaluate memory consumption and cold-start behavior before selecting backend hosting.

Do not assume a 512 MB free instance can run the existing backend successfully.

### Deployment requirements

- Dockerfile for the independent voice worker.
- Compatible Python version.
- Pinned dependencies.
- Model assets downloaded during the build where required.
- HTTPS backend.
- Secure service credentials.
- Health checks.
- Environment-based configuration.
- Graceful shutdown.
- No dependency on localhost after deployment.
- No dependency on a development tunnel.

---

# 20. LiveKit telephone configuration

After browser calling works:

1. Create a LiveKit Cloud project.
2. Select the free Build plan.
3. Verify Pakistan-based account eligibility.
4. Confirm that the included US number is available at zero cost.
5. Provision an eligible US local number.
6. Create a SIP dispatch rule.
7. Create an individual room for each incoming caller.
8. Dispatch the named dental voice agent.
9. Deploy the Python worker.
10. Test incoming telephone calls.
11. Verify correct call termination.
12. Check actual monthly usage.

Expected behavior:

```text
Person calls US number
          ↓
LiveKit receives call
          ↓
Creates isolated room
          ↓
Dispatches dental agent
          ↓
AI greets caller
          ↓
Conversation begins
```

The caller should not need a LiveKit account or application.

International telephone charges may apply to the caller.

---

# 21. Testing requirements

Preserve all existing tests and add automated tests for the voice functionality.

| Test | Expected result |
|---|---|
| Voice disabled | Existing chatbot continues working |
| Missing credentials | Graceful unavailable response |
| Invalid worker authentication | Request rejected |
| Duplicate transcript | Single agent execution |
| Patient interruption | Stale audio stopped |
| Empty speech | No unnecessary LLM request |
| Emergency statement | Fixed emergency response |
| Safety classifier failure | Safe fallback |
| Incorrect patient verification | No disclosure |
| Appointment summary interrupted | No confirmation |
| Ambiguous confirmation | No database mutation |
| Two concurrent callers | Isolated conversations |
| Provider quota exhausted | Graceful fallback |
| Microphone permission denied | Text alternative available |
| Call disconnected | Resources released |
| Reminder already sent | No duplicate reminder |
| Patient opted out | Reminder suppressed |
| Appointment cancelled | Reminder cancelled |

### Testing commands

Backend:

```bash
cd backend
python -m pytest -q
```

Frontend:

```bash
cd frontend
npm ci
npm run lint
npm run build
```

Voice worker:

```bash
cd voice_worker
python -m unittest
```

Mock external AI providers during automated testing.

Keep real telephone and live inference tests separate.

---

# 22. Performance targets

| Metric | Target |
|---|---:|
| End-of-turn detection | 250–500 ms |
| Speech recognition finalization | 100–400 ms |
| Safety classification | 100–350 ms |
| LLM response | 200–700 ms |
| First synthesized audio | 100–350 ms |
| Overall response latency | Ideally under 2.5 seconds |
| Interruption response | Ideally under 300 ms |
| Unauthorized appointment changes | 0 |
| Duplicate appointment bookings | 0 |

Measure these targets using actual conversations. Do not claim performance results without benchmarking.

---

# 23. Implementation order

Codex should follow this order.

### Milestone 1 — Repository preparation

- [ ] Inspect entire existing architecture.
- [ ] Read applicable development instructions.
- [ ] Create `feature/voice-agent` branch.
- [ ] Run existing tests.
- [ ] Establish baseline behavior.
- [ ] Add optional environment configuration.
- [ ] Verify existing features remain functional.

### Milestone 2 — Backend voice integration

- [ ] Implement voice-specific agent configuration.
- [ ] Restrict tool access.
- [ ] Add voice system prompt.
- [ ] Implement authenticated voice endpoints.
- [ ] Add LiveKit token generation.
- [ ] Implement safety responses.
- [ ] Add backend tests.

### Milestone 3 — LiveKit voice worker

- [ ] Create independent Python worker.
- [ ] Integrate LiveKit Agents.
- [ ] Integrate Silero VAD.
- [ ] Integrate contextual turn detection.
- [ ] Integrate STT.
- [ ] Integrate TTS.
- [ ] Connect existing FastAPI backend.
- [ ] Handle interruptions and disconnections.
- [ ] Add worker tests.

### Milestone 4 — Frontend

- [ ] Add voice-call button.
- [ ] Implement microphone permissions.
- [ ] Connect browser to LiveKit.
- [ ] Implement mute and end-call controls.
- [ ] Implement live conversation states.
- [ ] Add audio visualization.
- [ ] Test desktop and mobile layouts.

### Milestone 5 — Cloud deployment

- [ ] Verify free-tier availability.
- [ ] Deploy backend.
- [ ] Deploy frontend.
- [ ] Deploy LiveKit worker.
- [ ] Configure secrets.
- [ ] Test browser conversations.
- [ ] Verify operation with developer's PC switched off.

### Milestone 6 — Incoming telephone calls

- [ ] Provision eligible free US telephone number.
- [ ] Configure dispatch rules.
- [ ] Test real incoming calls.
- [ ] Verify call duration and resource cleanup.
- [ ] Measure actual free-tier consumption.

### Milestone 7 — Advanced functionality

- [ ] Patient concern classification.
- [ ] Callback requests.
- [ ] Staff dashboard.
- [ ] Patient verification.
- [ ] Secure voice appointment operations.
- [ ] Automated reminder scheduling.
- [ ] Simulated outbound calls.
- [ ] Optional future external SIP integration.

---

# 24. Official documentation

Codex should consult the latest official documentation before implementing provider-specific functionality.

- [LiveKit Agents](https://docs.livekit.io/agents/)
- [LiveKit Voice AI Quickstart](https://docs.livekit.io/agents/start/voice-ai-quickstart/)
- [LiveKit Phone Numbers](https://docs.livekit.io/telephony/start/phone-numbers/)
- [LiveKit Pricing](https://livekit.io/pricing)
- [LiveKit Free Quotas](https://docs.livekit.io/deploy/admin/quotas-and-limits/)
- [LiveKit Agent Deployment](https://docs.livekit.io/deploy/agents/)
- [LiveKit Incoming Calls](https://docs.livekit.io/telephony/accepting-calls/)
- [LiveKit Outbound Calls](https://docs.livekit.io/telephony/making-calls/outbound-calls/)
- [LiveKit Turn Detection](https://docs.livekit.io/agents/build/turns/)
- [Groq Speech Recognition](https://console.groq.com/docs/speech-to-text)
- [Groq Rate Limits](https://console.groq.com/docs/rate-limits)
- [Cartesia Documentation](https://docs.cartesia.ai/)
- [ElevenLabs Documentation](https://elevenlabs.io/docs)
- [Silero VAD](https://github.com/snakers4/silero-vad)

---

# 25. Final instructions to Codex

Copy the following instructions along with the plan above into your local Codex session.

```text
You are working on my existing AI Dental Assistant
repository, which is already open in VS Code.

Implement the complete cloud-based voice calling
agent according to the implementation plan provided.

First inspect my existing codebase, README,
AGENTS.md, dependencies, environment configuration,
database architecture, LangGraph implementation,
frontend design and tests.

Do not clone another copy of the repository.

Preserve my existing local modifications and all
working functionality.

Create a separate feature/voice-agent branch unless
an appropriate feature branch already exists.

Reuse my existing LangGraph agent, Groq integration,
Qdrant knowledge retrieval, safety classifier,
appointment services and database architecture.

Use LiveKit Agents and LiveKit Cloud for real-time
voice communication.

Use the integrated Silero VAD plugin and LiveKit's
contextual turn detector inside the cloud worker.

I cannot host any services on my personal computer.

All deployed services must function when my computer
is switched off.

Use renewable free-tier services wherever possible.

Do not subscribe to paid services, enable paid
overages or purchase telephone numbers.

Prioritize browser voice conversations and incoming
telephone calls.

Keep actual outbound telephone calls disabled until
a suitable carrier is authorized.

Implement natural conversational speech, interruption
handling, patient concern handling, safety escalation
and secure appointment management in phases.

Keep the existing chatbot fully functional even if
voice credentials are missing.

Create appropriate environment variable templates.
Never commit real credentials.

Use the latest compatible SDK interfaces and verify
them against current official documentation.

Implement functionality incrementally.

Run existing and new tests after each milestone.
Fix regressions before proceeding.

Use mocked providers whenever credentials are
unavailable so development can continue.

Do not claim that live integrations work until they
have been tested with actual services.

Do not push or merge changes without my permission.

Keep documentation updated.

At the end of each milestone, report:

1. What was implemented.
2. Which files were changed.
3. Which tests passed or failed.
4. What remains to be implemented.
5. Which credentials or external configuration
   are required from me.

Start with repository inspection and Milestone 1,
then proceed through all independently achievable
milestones without unnecessarily stopping for
confirmation.
```

**The primary goal is a fully cloud-hosted AI dental receptionist that people can speak to through a website or a real telephone number, with no recurring subscription costs within the available free allowances.**