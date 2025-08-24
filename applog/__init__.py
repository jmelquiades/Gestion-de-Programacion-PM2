# applog/__init__.py
from .applog import (
    write_dashboard,
    rotate_dashboard,
    clear_dashboard,
    write_detail,
)

__all__ = [
    "write_dashboard",
    "rotate_dashboard",
    "clear_dashboard",
    "write_detail",
]
