"""Fixed model-to-provider routing. Credentials never enter the run manifest."""

from .protocol import ALL, STRONG, WEAK, allowance, digest, limits

OPENAI = "openai"
LAB = "experiential"
URLS = {
    OPENAI: "https://api.openai.com/v1/responses",
    LAB: "https://api.experientiallabs.ai/v1/chat/completions",
}
KEY_NAMES = {OPENAI: "OPENAI_API_KEY", LAB: "EXPERIENTIAL_API_KEY"}


def provider(role, lab_luna):
    model = limits(role)[0]
    if model == WEAK and lab_luna:
        return LAB
    if model not in (STRONG, WEAK):
        raise ValueError("Unknown model")
    return OPENAI


def budget(role, lab_luna):
    """Return separate OpenAI dollars and conservative lab token reservation."""
    if provider(role, lab_luna) == LAB:
        _, prompt, output = limits(role)
        return 0.0, prompt + output
    return allowance(role), 0


def plan(n, lab_luna):
    dollars, tokens = zip(*(budget(role, lab_luna) for role in ALL))
    return f"OpenAI USD {n*sum(dollars):.2f}, lab tokens {n*sum(tokens):,}"


def wire(body, route):
    if route == OPENAI:
        return body
    if route != LAB or body["model"] != WEAK:
        raise ValueError("Unsupported lab route")
    return {
        "model": WEAK,
        "messages": [
            {"role": "system", "content": body["instructions"]},
            {"role": "user", "content": body["input"]},
        ],
        "max_tokens": body["max_output_tokens"],
        "reasoning_effort": body["reasoning"]["effort"],
        "stream": False,
    }


def request_hash(body, route):
    return digest({"endpoint": URLS[route], "body": wire(body, route)})


def lab_output(raw):
    choice = raw["choices"][0]
    reason = choice.get("finish_reason")
    text = choice.get("message", {}).get("content")
    complete = reason == "stop" and isinstance(text, str)
    usage = raw["usage"]
    tokens = usage.get("total_tokens")
    if tokens is None:
        tokens = usage["prompt_tokens"] + usage["completion_tokens"]
    if type(tokens) is not int or tokens <= 0:
        raise ValueError("Invalid lab token count")
    return ("completed" if complete else "incomplete", text if complete else "", tokens)
