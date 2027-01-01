import sys
from archive import D, read, event
from recognize import run

if __name__ == "__main__":
    e = event(read(D / "source" / (sys.argv[1] + ".json")))
    p = next(p for p in e["parts"] if p["page"] == int(sys.argv[2]))
    run([(e, p)])
