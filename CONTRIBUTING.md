# 开发与验证

使用 uv 和 Python 3.11–3.14。常规安装让适配器与 NoneBot 的包共享同一个 site-packages。运行以下命令安装当前工作区源码并测试；修改源码后重新执行第一行。

```shell
uv sync --locked --extra httpx --no-editable --reinstall-package nonebot-adapter-dingtalk
uv run --no-sync pytest
uv run --no-sync ruff check .
uv run --no-sync ruff format --check .
uv build
```

GitHub Actions 在 Linux 的最低和最高支持版本及 Windows 上运行测试。发布前配置 PyPI Trusted Publisher，绑定当前仓库的 `release.yml` 和 `pypi` 环境。版本标签须与 pyproject.toml 的版本相同，发布任务使用同一次构建生成的 wheel 和源码包。
