"""Client-only DingTalk Stream bot entrypoint using NoneBot2."""

from pathlib import Path

import nonebot
from nonebot.adapters.dingtalk import Adapter


def main() -> None:
    nonebot.init(driver="~httpx+~websockets")
    nonebot.get_driver().register_adapter(Adapter)
    nonebot.load_from_toml(str(Path(__file__).with_name("pyproject.toml")))
    nonebot.run()


if __name__ == "__main__":
    main()
