"""Minimal optimization worker entry point (B01.8 foundation)."""

import time


def main() -> None:
    """Keep worker process alive as foundation stub."""
    print("smogshift-worker: foundation stub ready", flush=True)
    while True:
        time.sleep(60)


if __name__ == "__main__":
    main()
