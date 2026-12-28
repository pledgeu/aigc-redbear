"""Print SQL for the verified database layout. Never connects or executes."""
import argparse
from pathlib import Path

SCHEMAS = {"domains": ("hidata_common", "hidata_ai"), "standalone": ("hidata_common", "hidata_common"),
           "legacy": ("public", "public")}
SCRIPTS = {"install": "key_totals.sql", "check": "check_key_totals.sql", "disable": "disable_key_totals.sql"}


def render(action, layout):
    app, tasks = SCHEMAS[layout]
    return Path(__file__).with_name(SCRIPTS[action]).read_text().replace("@app@", app).replace("@task@", tasks)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=SCRIPTS)
    parser.add_argument("layout", choices=SCHEMAS)
    args = parser.parse_args()
    print(render(args.action, args.layout))
