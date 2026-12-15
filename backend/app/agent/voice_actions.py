"""Spoken scheduling rules. The model can prepare a change but cannot execute one."""

import re

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage

from app.agent.tools import PREPARE_TOOLS, pending_action

_YES = re.compile(
    r"(?:(?:yes|yeah|yep|absolutely|correct|that s right|that s correct|that is correct)"
    r"(?: please| go ahead| please go ahead| i confirm| that s right| that s correct| thank you)?"
    r"|i confirm|please go ahead|go ahead|confirm)"
)
_VERBS = {"book": ("book",), "cancel": ("cancel",), "reschedule": ("move", "reschedule")}
_DIGITS = dict(zip("zero one two three four five six seven eight nine".split(), "0123456789"))
_DIGITS["oh"] = "0"


def explicit_yes(text: str, kind: str) -> bool:
    if "?" in text:
        return False
    words = " ".join(re.findall(r"\w+", text.casefold()))
    if _YES.fullmatch(words):
        return True
    verbs = "|".join(_VERBS[kind])
    return bool(re.fullmatch(
        rf"(?:yes |yeah )?(?:please )?(?:{verbs}) (?:it|that|the appointment)(?: please)?", words
    ))


def _numbers(text: str) -> list[str]:
    words = re.findall(r"[a-z]+|\d+", text.casefold())
    tokens = []
    repeat = 1
    for word in words:
        if word in ("double", "triple"):
            repeat = 2 if word == "double" else 3
            continue
        digit = _DIGITS.get(word, word if word.isdigit() else " ")
        tokens.append(digit * repeat)
        repeat = 1
    return "".join(tokens).split()


def check_request(reply: AIMessage, messages: list[BaseMessage], signed_in: bool) -> AIMessage:
    """Do not let the model invent a guest's phone or perform several changes together."""
    calls = reply.tool_calls
    verified_lookup = False
    for message in reversed(messages):
        if isinstance(message, HumanMessage):
            break
        if (isinstance(message, ToolMessage) and message.name == "find_my_appointments"
                and message.text.startswith("- Appointment #")):
            verified_lookup = True
    if not calls and not verified_lookup and re.search(
        r"\b(?:i(?:'ve| have)? (?:booked|cancelled|canceled|moved|rescheduled|confirmed)|"
        r"you(?:'re| are) (?:all set|booked)|(?:appointment|booking) (?:is|has been) "
        r"(?:now )?(?:confirmed|booked|cancelled|canceled|moved|rescheduled))\b", reply.text, re.I
    ):
        return AIMessage("I haven't changed anything on this turn. Would you like me to check your appointments?")
    if any(c["name"] == "confirm_action" for c in calls):
        return AIMessage("I haven't made a change. Which appointment would you like help with?")
    if sum(c["name"] in PREPARE_TOOLS for c in calls) > 1:
        return AIMessage("Let's handle one appointment at a time. Which one should we start with?")
    for call in calls:
        needs_mobile = call["name"] == "prepare_booking" or (
            not signed_in and call["name"] in {"find_my_appointments", "prepare_reschedule", "prepare_cancellation"}
        )
        if needs_mobile:
            digits = re.sub(r"\D", "", str(call["args"].get("phone") or ""))
            if len(digits) < 7 or not any(
                digits in _numbers(m.text) for m in messages if isinstance(m, HumanMessage)
            ):
                return AIMessage("Could you say the full mobile number, one digit at a time?")
    return reply


def readback(message: ToolMessage) -> str:
    """Use the checked tool summary, never a model-written substitute."""
    action = message.artifact
    details = ". ".join(line[2:] for line in message.text.splitlines() if line.startswith("- "))
    details = re.sub(r"Appointment #\d+: |\s*\(confirmed\)", "", details)
    details = details.replace("&", "and").replace(". New time: ", ". The new time is ")
    if action["action"] == "book":
        phone = action["phone"].strip()
        details = details.replace("mobile " + phone, "mobile " + " ".join(re.findall(r"\d", phone)))
    if action.get("new_dentist_slug"):
        slug = action["new_dentist_slug"]
        details = details.replace(slug, "Doctor " + slug.replace("-", " ").title())
    verb = _VERBS[action["action"]][0]
    return f"Let me read that back. {details}. Shall I {verb} it? Please say yes or no."


def automatic_reply(messages: list[BaseMessage]) -> dict | None:
    """Called only after the safety check. Only a fully played summary reaches history."""
    latest = messages[-1]
    if isinstance(latest, ToolMessage):
        for message in reversed(messages):
            if not isinstance(message, ToolMessage):
                break
            if message.name in PREPARE_TOOLS and message.artifact:
                return {"messages": [AIMessage(readback(message))]}
    if not isinstance(latest, HumanMessage):
        return None
    action, _ = pending_action(messages)
    if not action:
        return None
    if explicit_yes(latest.text, action["action"]):
        # Only the voice service can consume this instruction, under the call row lock.
        return {"messages": [AIMessage("Let me check that.")], "voice_action": action}
    words = " ".join(re.findall(r"\w+", latest.text.casefold()))
    if words in {"no", "no thanks", "no thank you", "stop", "never mind", "nevermind", "don t"}:
        return {"messages": [AIMessage("Okay, I haven't made that change. How else can I help?")]}
    if words in {"yes", "maybe", "perhaps", "i guess", "not sure", "i think so", "maybe yes", "um", "okay", "ok"}:
        return {"messages": [AIMessage("I haven't made that change. Would you like me to check the details again?")]}
    return None
