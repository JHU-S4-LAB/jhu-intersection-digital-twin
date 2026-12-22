"""Reproduce the key results of an intersection from the acquisition pipeline's store.

    python scripts/reproduce.py [--site <name>] list
    python scripts/reproduce.py [--site <name>] <result>
    python scripts/reproduce.py [--site <name>] all

The same as `python -m twin [--site <name>] reproduce ...`. The tests are in `twin/results.py`. The days, the seeds, the
changes to the model and the expected numbers of each intersection are in its `data/key_results.json`.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from twin import results  # noqa: E402

if __name__ == "__main__":
    results.main()
