"""
check_answers.py - the correct answer to every demo question, and how the agent did

  python agent/check_answers.py                 print the ground truth (answers.sql)
  python agent/check_answers.py --agent         also ask the agent each question, without
                                                and with --context, and score its numbers

Needs ATHENA_WORKGROUP, SILVER_DATABASE and GOLD_DATABASE (`make agent-env`).
"""
import argparse
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from data_agent import Warehouse, as_text, from_env  # noqa: E402

TOLERANCE = 0.005  # 0.5 %


def load_questions():
    text = (Path(__file__).parent / "answers.sql").read_text()
    out = []
    for chunk in text.split(";"):
        if "SELECT" not in chunk:
            continue
        title = next(l for l in chunk.splitlines() if l.startswith("-- Q"))
        question = re.sub(r"^-- Q\d+\.\s*", "", title)
        out.append((title.lstrip("- "), question, chunk.strip()))
    return out


def numbers(text):
    """Every number in a text, with k/m/bn and % understood."""
    found = []
    for m in re.finditer(r"(-?[\d,]*\.?\d+)\s*(bn|billion|m\b|million|k\b|thousand|%)?", text, re.I):
        try:
            v = float(m.group(1).replace(",", ""))
        except ValueError:
            continue
        unit = (m.group(2) or "").lower()
        v *= {"bn": 1e9, "billion": 1e9, "m": 1e6, "million": 1e6, "k": 1e3, "thousand": 1e3, "%": 0.01}.get(unit, 1)
        found.append(v)
    return found


def correct(expected, answer_text):
    try:
        target = float(expected)
    except ValueError:
        return expected.lower().replace("_", " ") in answer_text.lower().replace("_", " ")
    return any(abs(v - target) <= abs(target) * TOLERANCE for v in numbers(answer_text))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--agent", action="store_true", help="ask the agent too and score it")
    args = parser.parse_args()

    silver, gold = os.environ.get("SILVER_DATABASE"), os.environ.get("GOLD_DATABASE")
    if not (silver and gold and os.environ.get("ATHENA_WORKGROUP")):
        raise SystemExit("Set ATHENA_WORKGROUP, SILVER_DATABASE and GOLD_DATABASE (make agent-env).")
    wh = Warehouse(os.environ["ATHENA_WORKGROUP"], [gold, silver], os.environ.get("AWS_REGION"))

    agents = {"raw": from_env(False), "context": from_env(True)} if args.agent else {}
    score = {k: 0 for k in agents}
    questions = load_questions()
    for title, question, sql in questions:
        cols, rows, _ = wh.query(sql.format(gold=gold, silver=silver), 10)
        print(f"\n{title}\n" + "\n".join("   " + line for line in as_text(cols, rows).splitlines()))
        expected = rows[0][cols.index("answer")] if rows else None
        for mode, agent in agents.items():
            result = agent.ask(question)
            ok = expected is not None and correct(expected, result.answer)
            score[mode] += ok
            print(f"   agent [{mode:7s}] {'CORRECT' if ok else 'WRONG  '}  {' '.join(result.answer.split())[:160]}")
    for mode, s in score.items():
        print(f"\nAgent {mode}: {s}/{len(questions)} correct")


if __name__ == "__main__":
    main()
