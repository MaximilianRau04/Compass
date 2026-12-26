"""Write the daily brief or the news report on a machine of your own (not on the server):

    cd backend && uv run python -m app.local_routine daily

Gets the prompt and the data from Compass, lets the model write the text and sends it back. The
model is Ollama (OLLAMA_URL, OLLAMA_MODEL) or any OpenAI compatible API (LLM_URL, LLM_MODEL,
LLM_API_KEY). Needs COMPASS_URL and ROUTINE_TOKEN in that machine's .env. Meant for a systemd user
timer (infra/laptop/); exits with status 1 if something failed, so systemd tries again.
"""

import argparse
import logging
import sys

from app import llm, remote, routines
from app.config import get_settings

log = logging.getLogger("compass.local_routine")


def run(kind: str) -> str:
    settings = get_settings()
    if not settings.compass_url or not settings.routine_token:
        raise SystemExit("COMPASS_URL and ROUTINE_TOKEN must be set")
    path = f"/api/ingest/routine/{kind}"
    job = remote.api(settings.routine_token, "GET", path)
    if job is None:
        return f"{kind}: nothing to write about"
    model = llm.for_routines()
    body = routines.write(routines.Job(**job), model)
    remote.api(settings.routine_token, "POST", path, {"body": body, "model": model.name})
    return f"{kind}: saved, {len(body)} characters by {model.name}"


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m app.local_routine")
    parser.add_argument("kind", choices=routines.KINDS)
    kind = parser.parse_args().kind
    logging.basicConfig(level=get_settings().log_level, format="%(levelname)s %(message)s")
    try:
        print(run(kind))
    except (OSError, llm.LLMError) as exc:  # VPN down, wrong token, model not running
        log.error("%s: %s", exc.__class__.__name__, exc)
        sys.exit(1)


if __name__ == "__main__":
    main()
