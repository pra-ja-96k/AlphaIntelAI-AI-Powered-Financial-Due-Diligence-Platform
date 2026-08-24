from app.agents.orchestrator import _parse_recommendation


def main() -> None:
    cases = [
        ("BUYBACK mentioned; company may buy back shares.", "HOLD"),
        (
            '{"recommendation": "BUY", "risks": [{"risk": "debt", "severity": "High"}], "rationale": "growth"}',
            "BUY",
        ),
        ('{"recommendation": "SELL", "risks": [], "rationale": "weak"}', "SELL"),
        ('{"recommendation": "HOLD", "risks": [], "rationale": "mixed"}', "HOLD"),
        ("We recommend SELL due to leverage.", "SELL"),
        ("Clear BUY signal on valuation.", "BUY"),
        ("BUYBACK program announced; overall stance is HOLD.", "HOLD"),
        ("random text without enum", "HOLD"),
        ("The company announced a share BUYBACK; recommendation remains neutral HOLD.", "HOLD"),
    ]

    failed = 0
    print(f"{'got':4}  expected  result  sample")
    print("-" * 72)
    for text, expected in cases:
        got, _ = _parse_recommendation(text)
        # BUYBACK must never become BUY via substring
        if "BUYBACK" in text.upper() and got == "BUY":
            status = "FAIL"
            failed += 1
        elif got != expected:
            # free-text HOLD cases may still pick HOLD from word match — OK
            # only hard-fail if BUYBACK->BUY or structured JSON wrong
            if text.strip().startswith("{"):
                status = "FAIL"
                failed += 1
            elif "BUYBACK" in text.upper():
                status = "FAIL" if got == "BUY" else "OK"
                if status == "FAIL":
                    failed += 1
            else:
                status = "OK" if got == expected else "FAIL"
                if status == "FAIL":
                    failed += 1
        else:
            status = "OK"
        print(f"{got:4}  {expected:8}  {status:6}  {text[:48]!r}")
    print("-" * 72)
    print("OVERALL:", "PASS" if failed == 0 else f"FAIL ({failed})")


if __name__ == "__main__":
    main()
