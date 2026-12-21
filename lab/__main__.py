import json
import argparse
import os
from pathlib import Path
import runpy
import sys
import traceback
from lab.safety import offline_lab
from lab.fixtures import seed
from contextlib import ExitStack
from lab.exception_scenarios import SCENARIOS, exception_scenario
from lab.multiservice import SCENARIOS as MULTISERVICE_SCENARIOS, multiservice_scenario
from lab.posture import SCENARIOS as POSTURE_SCENARIOS, posture_scenario

def select_scenario(exercise=None, scenario=None):
    if scenario is not None:
        return scenario
    name = Path(exercise).name.lower() if exercise else ""
    return {"exercise02.py": "pagination", "exercise03.py": "ex3-success",
            "exercise04.py": "ex4-success", "exercise05.py": "ex5-mixed"}.get(name, "baseline")

def run(exercise=None, scenario=None):
    with offline_lab() as session, ExitStack() as stack:
        selected = select_scenario(exercise, scenario)
        if selected == "pagination":
            from lab.pagination import seed_pagination
            resources = seed_pagination(session)
        elif selected == "baseline":
            resources = seed(session)
        elif selected in SCENARIOS:
            resources = stack.enter_context(exception_scenario(session, selected))
        elif selected in MULTISERVICE_SCENARIOS:
            resources = stack.enter_context(multiservice_scenario(session, selected))
        elif selected in POSTURE_SCENARIOS:
            resources = stack.enter_context(posture_scenario(session, selected))
        else:
            raise ValueError(f"Unknown lab scenario: {selected}")
        if exercise:
            runpy.run_path(exercise, init_globals={"session": session, "resources": resources}, run_name="__main__")
        else:
            print(json.dumps(resources, indent=2))

def main(argv=None):
    parser = argparse.ArgumentParser(description="Run an exercise inside the offline AWS lab.")
    parser.add_argument("exercise", nargs="?")
    parser.add_argument("--traceback", action="store_true", help="Show full error details")
    parser.add_argument("--scenario", choices=["baseline", "pagination", *SCENARIOS, *MULTISERVICE_SCENARIOS, *POSTURE_SCENARIOS],
                        help="Defaults: exercise02.py=pagination; exercise03.py=ex3-success; exercise04.py=ex4-success; exercise05.py=ex5-mixed; others=baseline")
    args = parser.parse_args(argv)
    try:
        run(args.exercise, args.scenario)
    except Exception as error:
        if args.traceback or os.environ.get("LAB_TRACEBACK") == "1":
            raise
        frames = traceback.extract_tb(error.__traceback__)
        target = Path(args.exercise).resolve() if args.exercise else None
        exercise_frames = [f for f in frames if target and Path(f.filename).resolve() == target]
        frame = (exercise_frames or frames)[-1]
        location = f"{Path(frame.filename).name}:{frame.lineno}"
        if isinstance(error, SyntaxError) and error.filename:
            location = f"{Path(error.filename).name}:{error.lineno}"
        color = sys.stderr.isatty() or os.environ.get("FORCE_COLOR") == "1"
        pink, cyan, reset = ("\033[95m", "\033[96m", "\033[0m") if color else ("", "", "")
        print(f"{cyan}{location}{reset}  {pink}{type(error).__name__}{reset}: {error}", file=sys.stderr)
        return 1
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
