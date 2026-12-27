"""测试隔离：每个用例使用独立的临时数据目录，绝不触碰真实 ~/.liandianqi。"""

import pytest

from app import config


@pytest.fixture(autouse=True)
def isolated_data_dir(tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    monkeypatch.setenv(config.DATA_DIR_ENV, str(data_dir))
    config.set_data_dir(data_dir)
    config.ensure_dir()
    yield data_dir
    config.set_data_dir(None)