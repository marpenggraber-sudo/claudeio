"""建表脚本：按 ORM 模型在 MySQL 中创建全部表（新库 docmodify，无历史数据需要兼容）。

用法：
    cd agent_backend
    python -m app.init_db
"""
from __future__ import annotations

from app.db import get_engine
from app.models import Base


def main() -> None:
    engine = get_engine()
    Base.metadata.create_all(engine)
    from sqlalchemy import inspect

    tables = inspect(engine).get_table_names()
    print("当前库中的表：", tables)


if __name__ == "__main__":
    main()
