"""Reset and seed demo data: python scripts/seed.py (run from backend/, needs DEMO_MODE=true)."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.seed import seed_demo  # noqa: E402

if __name__ == "__main__":
    print(json.dumps(seed_demo(), indent=2))
