# -*- coding: utf-8 -*-
"""Единый контракт исключений сервисного слоя (без зависимости от Flask)."""


class ServiceError(Exception):
    """Базовая ошибка бизнес-логики с человекочитаемым сообщением."""


class ValidationError(ServiceError):
    """Некорректные входные данные или нарушение доменного правила."""


class NotFoundError(ServiceError):
    """Запрошенная сущность не найдена."""


class ConflictError(ServiceError):
    """Конфликт состояния (например, превышение лимита активных целей A)."""


class DatabaseBusyError(ServiceError):
    """База данных временно заблокирована другим процессом (SQLITE_BUSY/LOCKED)."""
