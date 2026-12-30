"""Route an everyday summarization prompt in balanced mode.

Makes a live, billed API call. Run from the repo root:

    python -m examples.route_balanced
"""

from examples._demo import run

PROMPT = (
    "Summarize this service agreement in three bullet points:\n\n"
    "1. Acme Hosting provides 99.9% monthly uptime for API endpoints and issues "
    "a 10% service credit if uptime falls below that target.\n"
    "2. Customer pays $400 per month on net-30 terms and may cancel with 30 days' "
    "written notice before the next billing cycle.\n"
    "3. Either party's aggregate liability is capped at the fees paid during the "
    "preceding 12 months, excluding breaches of confidentiality."
)


def main() -> None:
    run(PROMPT, mode="balanced")


if __name__ == "__main__":
    main()
