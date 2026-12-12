"""Local interactive comparison only. No network or file access."""
import getpass
import hmac
import os
import sys
import warnings


def main():
    if not sys.stdin.isatty():
        sys.exit("Use an interactive container terminal.")
    warnings.simplefilter("error", getpass.GetPassWarning)
    for name in ("EMAIL", "PASSWORD"):
        configured = os.environ.get("POWERSHOP_"+name, "")
        if name == "EMAIL":
            configured = configured.strip()
        if not configured:
            print(name, "missing")
            continue
        entered = getpass.getpass("Secure " + name.lower() + " (hidden): ")
        matches = hmac.compare_digest(configured.encode(), entered.encode())
        print(name, "matches" if matches else "differs")


if __name__ == "__main__":
    main()
