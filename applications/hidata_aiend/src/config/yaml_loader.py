from pathlib import Path

import yaml


class YamlLoader:
    def __init__(self):
        self.base_path = Path(__file__).parent.parent / "configs"

    def load(self, filename: str):
        path = self.base_path / filename

        with open(path, encoding="utf-8") as f:
            return yaml.safe_load(f)


yaml_loader = YamlLoader()
