"""Write a Markdown summary of JUnit XML files to $GITHUB_STEP_SUMMARY.

Usage: python junit_summary.py "Title" file1.xml [file2.xml ...]
Counts passed, failed, errored and skipped tests and lists failures by
name, with the reason as an annotation. Skipped tests are reported as
skipped, never as passed.
"""

import os
import sys
import xml.etree.ElementTree as ET


def annotate(name: str, case: ET.Element) -> None:
    """Show the failure on the run's page. The full log needs a GitHub
    sign-in, and an intermittent failure may not happen again."""
    problem = case.find("failure") if case.find("failure") is not None else case.find("error")
    lines = (problem.text or "").strip().splitlines()
    reason = [line for line in lines if line.startswith("E ")][:12] or lines[-6:]
    message = "\n".join([name, *reason])[:3000]
    print("::error title=Test failed::" + message.replace("%", "%25").replace("\r", "").replace("\n", "%0A"))


def main() -> int:
    title, files = sys.argv[1], sys.argv[2:]
    passed = failed = skipped = 0
    failures: list[str] = []
    for path in files:
        if not os.path.exists(path):
            failures.append(f"{path}: report missing (the test step did not finish)")
            continue
        for case in ET.parse(path).getroot().iter("testcase"):
            name = f"{case.get('classname', '')}::{case.get('name', '')}"
            if case.find("failure") is not None or case.find("error") is not None:
                failed += 1
                failures.append(name)
                annotate(name, case)
            elif case.find("skipped") is not None:
                skipped += 1
            else:
                passed += 1
    lines = [f"### {title}", "", "| Passed | Failed | Skipped |", "|---|---|---|", f"| {passed} | {failed} | {skipped} |"]
    if failures:
        lines += ["", "**Failures**", ""] + [f"- `{name}`" for name in failures[:100]]
    text = "\n".join(lines) + "\n"
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as handle:
            handle.write(text)
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
