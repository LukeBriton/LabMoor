"""Harmless local example; remote execution needs separate approval."""

import json

if __name__ == "__main__":
    print(json.dumps({"kind": "cpu_smoke", "result": sum(range(10))}))
