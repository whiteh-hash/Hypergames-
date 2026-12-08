"""Modelos de petición HTTP y utilidades de identificación de jobs."""

from __future__ import annotations

import time
import uuid
from typing import Any

from pydantic import BaseModel, Field


class GenerateRequest(BaseModel):
    prompt: str = Field(min_length=3, max_length=2000)
    options: dict[str, Any] = Field(default_factory=dict)


class RefineRequest(BaseModel):
    prompt: str = Field(min_length=2, max_length=500)


def new_job_id() -> str:
    return time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]
