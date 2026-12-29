"""Check the dedicated R2 backup bucket's expected expiration rule."""

import json
import sys


def validate_lifecycle(configuration: object) -> None:
    if not isinstance(configuration, dict) or not isinstance(configuration.get("Rules"), list):
        raise ValueError("Invalid bucket lifecycle configuration.")
    rules = configuration["Rules"]
    if any(not isinstance(rule, dict) for rule in rules):
        raise ValueError("Invalid bucket lifecycle rule.")
    enabled = [rule for rule in rules if rule.get("Status") == "Enabled"]
    expiration_rules = [rule for rule in enabled if "Expiration" in rule]
    if len(expiration_rules) != 1 or any(
        "Expiration" not in rule and (
            "AbortIncompleteMultipartUpload" not in rule or "Transitions" in rule
        )
        for rule in enabled
    ):
        raise ValueError("The dedicated backup bucket must have one expiration rule and no other object rules.")
    rule = expiration_rules[0]
    if (rule.get("Filter") != {"Prefix": "collection/"} or rule.get("Expiration") != {"Days": 30}
            or "Transitions" in rule):
        raise ValueError("The lifecycle rule must expire the collection/ prefix after 30 days.")


def main() -> int:
    try:
        validate_lifecycle(json.load(sys.stdin))
    except (ValueError, json.JSONDecodeError) as exc:
        print(f"Backup lifecycle check failed: {exc}", file=sys.stderr)
        return 1
    print("Backup lifecycle check passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
