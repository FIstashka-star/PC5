"""Конфигурация бота: токен, адрес сервера, лимиты."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent


@dataclass
class Config:
    token: str = field(repr=False)
    base_url: str = "https://games-test.datsteam.dev"
    max_requests_per_sec: float = 3.0
    request_timeout: float = 2.0


def load_config() -> Config:
    token = os.environ.get("DATS_TOKEN", "").strip()
    source = "DATS_TOKEN"
    if not token:
        token_file = PROJECT_DIR / "token.txt"
        if token_file.exists():
            source = token_file.name
            try:
                token = token_file.read_text(encoding="utf-8-sig").strip()
            except UnicodeDecodeError:
                raise ValueError("Сохраните token.txt в UTF-8 и повторите запуск.") from None
    if not token:
        raise SystemExit(
            "Не найден токен команды.\n"
            "Задайте переменную окружения DATS_TOKEN или положите токен в token.txt."
        )
    if token.casefold().startswith(("скопируйте ", "вставьте ")) or token.casefold() in {
        "your-token", "your_team_token", "ваш-токен", "ваш_токен", "<token>",
    }:
        raise ValueError(f"{source} содержит текст шаблона. Замените его токеном команды из Telegram.")
    if not token.isascii() or not token.isprintable() or any(char.isspace() for char in token):
        raise ValueError(
            f"{source} содержит недопустимые символы. Вставьте токен команды из Telegram одной строкой."
        )
    base_url = os.environ.get("DATS_URL", Config.base_url).rstrip("/")
    return Config(token=token, base_url=base_url)
