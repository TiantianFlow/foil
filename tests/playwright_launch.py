"""How the browser fixtures launch Chromium.

Unset or empty, ``FOIL_PLAYWRIGHT_CHANNEL`` adds nothing, so CI keeps the
bundled headless shell. A set value is Playwright's ``channel``, for a
machine that already has that browser.
"""

from __future__ import annotations

import os


def chromium_launch_options() -> dict[str, str]:
    """Launch options from ``FOIL_PLAYWRIGHT_CHANNEL``. Empty when it is unset."""

    channel = os.environ.get("FOIL_PLAYWRIGHT_CHANNEL", "").strip()
    if not channel:
        return {}
    return {"channel": channel}
