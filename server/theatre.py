import sys
from pathlib import Path

sys.path[0] = str(Path(__file__).resolve().parents[1])
from theatre.cli import main

main()
